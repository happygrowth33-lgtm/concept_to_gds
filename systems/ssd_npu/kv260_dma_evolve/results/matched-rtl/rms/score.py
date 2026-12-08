"""Project measured op4 deltas onto two pinned whole-request cycle ledgers."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("campaign", type=Path)
parser.add_argument("run", type=Path)
args = parser.parse_args()
gold = {
    "full": ("f81a043915ea7710825f0713e4d53942e5ef1e9e78c12d20080a7148d877040e", "e46ca444a7852c3368ad03796fb99bb9de3c18b653ae6b9f178e780b38ecda37"),
    "storage": ("a79df97ec131b9cd5a47a601822ea10cb65d669dadde2699463329d73140e238", "bb39eb53427579a24f7030ed63128837473ed2a62d1051371a4d5b988ff0f77e"),
}


def rows(name):
    parsed = {}
    for line in (args.run / f"{name}.log").read_text().splitlines():
        label, *values = line.split()
        parsed[label] = dict(word.split("=") for word in values)
    return parsed


before, after = rows("base"), rows("candidate")
savings = {}
for case in ("normal-k", "normal-attn", "normal-embedding"):
    a, b = before[case], after[case]
    n = int(a["width"])
    for field in ("width", "exact", "hash", "ar", "r", "aw", "w", "b", "read_states", "write_states", "load", "gain_states"):
        assert a[field] == b[field], (case, field)
    delta = int(a["cycles"]) - int(b["cycles"])
    assert int(a["exact"]) == n and delta == 12 * (n // 4 - 1)
    assert delta / int(a["cycles"]) >= 0.20
    savings[n] = delta

results = {}
total_cycles = total_saved = total_op4 = 0
for name, pins in gold.items():
    directory = args.campaign / f"{name}16-lines1-24-12-run"
    for file, pin in zip(["full.csv", "result.json"], pins):
        assert sha256((directory / file).read_bytes()).hexdigest() == pin
    summary = json.loads((directory / "result.json").read_bytes())
    assert summary["complete"] and summary["axi_latency_minimum_cycles"] == {"first_read":24, "write_response":12}
    counts = {256:0, 640:0}
    op4 = 0
    with (directory / "full.csv").open() as f:
        for row in csv.reader(f):
            if row[:1] == ["retire"] and row[3] == "4":
                width = int(row[5]) // 4
                assert int(row[4]) == 8 * width and int(row[5]) == 4 * width
                counts[width] += 1
                op4 += int(row[-1])
    cycles = summary["request_cycles"]
    saved = sum(counts[n] * savings[n] for n in counts)
    results[name] = dict(commands_by_width=counts, op4_cycles=op4, request_cycles=cycles, projected_saved_cycles=saved)
    total_cycles += cycles
    total_saved += saved
    total_op4 += op4
results["joint"] = dict(request_cycles=total_cycles, measured_baseline_op4_cycles=total_op4,
                        projected_saved_cycles=total_saved, projected_request_cycles=total_cycles-total_saved,
                        projected_request_cycle_reduction_fraction=total_saved/total_cycles,
                        projected_op4_cycle_reduction_fraction=total_saved/total_op4,
                        projected_fixed_clock_speedup=total_cycles/(total_cycles-total_saved),
                        bound_if_all_op4_cycles_removed=total_cycles/(total_cycles-total_op4))
print(json.dumps(results, indent=2))
