"""Derive matched per-port traffic and phase counts from the two completed full-top logs."""
import csv
import hashlib
import json
import sys
from pathlib import Path


def demand(condition, reason):
    if not condition:
        raise ValueError(reason)


def counters():
    return dict(ar=0, r=0, aw=0, w=0, b=0, wbytes=0)


def measure(folder):
    raw = (folder / "full.csv").read_bytes()
    pm = {}
    copies = []
    phases = {name: {"descriptors": 0, "active_clocks": 0, "ports": [counters() for _ in range(4)]}
              for name in ("first_two_prompt_positions", "remaining_positions")}
    timeline = set()
    for r in csv.reader(raw.decode().splitlines()):
        if r[0] == "port":
            pos, pc, port, rb, wb, ar, b = map(int, r[1:])
            key = pos, pc, port
            demand(key not in pm, "duplicate port counters")
            pm[key] = (rb, wb, ar, b)
        elif r[0] == "retire":
            pos, pc = map(int, r[1:3])
            demand((pos, pc) not in timeline, "duplicate retirement")
            timeline.add((pos, pc))
            phase = phases["first_two_prompt_positions" if pos < 2 else "remaining_positions"]
            phase["descriptors"] += 1
            phase["active_clocks"] += int(r[-1])
        elif r[0] == "publication":
            slot, w, b, cycle = map(int, r[1:])
            copies.append(dict(slot=slot, hp=0, w=w, b=b, cycle=cycle))
    sidecar = (folder / "axi.csv").read_bytes()
    seen = set()
    for row in csv.DictReader(sidecar.decode().splitlines()):
        pos, pc, hp = (int(row[k]) for k in ("position", "pc", "hp"))
        key = pos, pc, hp
        demand(key not in seen and (pos, pc) in timeline, "duplicate/unowned AXI interval")
        seen.add(key)
        p = phases["first_two_prompt_positions" if pos < 2 else "remaining_positions"]["ports"][hp]
        for k in p:
            p[k] += int(row[k])
        observed = int(row["r"]) * 16, int(row["wbytes"]), int(row["ar"]), int(row["b"])
        demand(pm.pop(key, (0, 0, 0, 0)) == observed, "AXI counters differ")
        demand(row["aw"] == row["b"], "AW/B interval imbalance")
    demand(not pm and len(seen) == 4 * len(timeline), "incomplete AXI intervals")
    return {"full_csv_sha256": hashlib.sha256(raw).hexdigest(), "axi_csv_sha256": hashlib.sha256(sidecar).hexdigest(),
            "phases": phases, "public_copy_events_outside_descriptors": copies}


def main(root, output):
    runs = {label: measure(root / label) for label in ("pair", "scalar")}
    score = json.loads((root / "receipt.json").read_text())
    for label, result in runs.items():
        scored = score["runs"]["serial" if label == "scalar" else label]
        ports = [p for phase in result["phases"].values() for p in phase["ports"]]
        copies = result["public_copy_events_outside_descriptors"]
        demand(result["full_csv_sha256"] == scored["trace_sha256"], "wrong scored trace")
        demand(sum(p["r"] * 16 for p in ports) == scored["read_bytes"], "read byte total")
        demand(sum(p["wbytes"] for p in ports) == scored["descriptor_dynamic_strobe_write_bytes"], "write byte total")
        demand(sum(p["ar"] for p in ports) == scored["physical_AR"], "AR total")
        demand(sum(p["b"] for p in ports) + sum(e["b"] for e in copies) == scored["physical_B"], "B total")
    output.write_text(json.dumps({"read_beat_bytes": 16, "profile": "24/12; all counters from full-device AXI",
                                  "runs": runs}, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
