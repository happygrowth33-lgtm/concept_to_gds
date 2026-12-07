#!/usr/bin/env python3
"""Score the four-port in-place FFN against the HP2 fused-arena baseline on one frozen request.

Fails unless both full-device replays completed, the candidate striped all three
matrices of every FFN command over HP0..HP3, and both runs moved identical FFN
input and output bytes through DDR.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

MATRIX = 1392640
STREAMS = ("gate", "up", "down", "activation", "other")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(run):
    assert (run/"full.code").read_text().strip() == "0", f"{run} did not complete"
    rows = {"ffn": [], "ddr_token": [], "token": [], "summary": [], "engine": [], "port": [], "retire": []}
    with (run/"full.csv").open() as reader:
        for kind, *fields in csv.reader(reader):
            rows[kind].append(list(map(int, fields)))
    ffn = {}
    for position, index, layer, cycles, *ledger in rows["ffn"]:
        ffn[position, layer] = {"index": index, "cycles": cycles,
                                "bytes": {name: ledger[4*i:4*i+4] for i, name in enumerate(STREAMS)}}
    assert len(ffn) == len(rows["ffn"]) == 126
    ports = [[0, 0] for _ in range(4)]
    current = {}
    for position, index, lane, r_bytes, w_bytes, ar, b in rows["port"]:
        current[position, index, lane] = (r_bytes, w_bytes)
        ports[lane][0] += r_bytes
        ports[lane][1] += w_bytes
    return {"ffn": ffn, "tokens": [t[1] for t in rows["token"]], "summary": rows["summary"][0],
            "engine": {e[0]: {"commands": e[1], "r_bytes": e[2], "w_bytes": e[3]} for e in rows["engine"]},
            "engine_cycles": {op: sum(r[-1] for r in rows["retire"] if r[2] == op) for op in {r[2] for r in rows["retire"]}},
            "hp": ports, "input": (run/"ffn-in.bin").read_bytes(), "output": (run/"ffn-out.bin").read_bytes(),
            "revision": (run/"system-revision").read_text().strip(), "order": [(r[0], r[2]) for r in rows["ffn"]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("native_index", type=Path)
    parser.add_argument("native_capture", type=Path)
    args = parser.parse_args()
    base, cand = load(args.baseline), load(args.candidate)
    assert base["tokens"] == cand["tokens"] and len(base["tokens"]) == 2
    assert base["summary"][0] == cand["summary"][0] == 3801 and base["order"] == cand["order"]
    assert len(base["input"]) == 126*688 and len(base["output"]) == 126*2560
    # Same DDR bytes into and out of every FFN command in both runs.
    assert base["input"] == cand["input"], "FFN inputs differ between runs"
    assert base["output"] == cand["output"], "FFN outputs differ between runs"
    for key, item in cand["ffn"].items():
        for name in ("gate", "up", "down"):
            assert item["bytes"][name] == [MATRIX//4]*4, f"candidate {name} not striped at {key}"
        assert item["bytes"]["activation"] == [688, 0, 0, 0] and item["bytes"]["other"] == [0]*4
        old = base["ffn"][key]["bytes"]
        assert all(old[name] == [0, 0, MATRIX, 0] for name in ("gate", "up", "down")), "baseline is not HP2-only"
    # Native A53 capture: prefill positions 0..5 then one decode position.
    blob = args.native_capture.read_bytes()
    jobs = {(j["phase"], j["tensor"]): j for j in json.loads(args.native_index.read_text())["jobs"]}
    native = {"cases": 0, "input_equal": 0, "output_equal": 0, "output_equal_given_input": 0}
    for slot, (position, layer) in enumerate(cand["order"]):
        phase, token = ("prefill", position) if position < 6 else ("decode", 0)
        gate, down = (jobs[phase, f"blk.{layer}.ffn_{role}.weight"] for role in ("gate", "down"))
        if gate["batch"] == 1 and phase == "prefill":
            if position != 5:
                continue
            token = 0
        want_in = blob[gate["input_offset"]+680*token:gate["input_offset"]+680*(token+1)]
        want_out = blob[down["native_f32_offset"]+2560*token:down["native_f32_offset"]+2560*(token+1)]
        same_in = cand["input"][688*slot:688*slot+680] == want_in
        same_out = cand["output"][2560*slot:2560*(slot+1)] == want_out
        native["cases"] += 1
        native["input_equal"] += same_in
        native["output_equal"] += same_out
        native["output_equal_given_input"] += same_in and same_out
        assert same_out or not same_in, f"native input reproduced but output differs at {position},{layer}"

    def cycles(run):
        values = [v["cycles"] for v in run["ffn"].values()]
        return {"commands": len(values), "total": sum(values), "min": min(values), "max": max(values)}

    b, c = cycles(base), cycles(cand)
    report = {
        "request": "six prompt positions and one generated position, 3,801 retirements, no AXI stalls",
        "baseline_revision": base["revision"], "candidate_revision": cand["revision"],
        "delivered_token_ids": cand["tokens"], "tokens_equal": True,
        "ffn_input_sha256": sha(cand["input"]), "ffn_output_sha256": sha(cand["output"]),
        "ffn_inputs_and_outputs_identical_between_runs": True,
        "ffn_commands": 126,
        "ffn_cycles": {"baseline": b, "candidate": c,
                       "saved": b["total"]-c["total"], "ratio": round(b["total"]/c["total"], 4)},
        "whole_request_cycles": {"baseline": base["summary"][2], "candidate": cand["summary"][2],
                                 "saved": base["summary"][2]-cand["summary"][2],
                                 "ratio": round(base["summary"][2]/cand["summary"][2], 4)},
        "engine_cycles": {"baseline": base["engine_cycles"], "candidate": cand["engine_cycles"]},
        "ffn_read_bytes_per_command": {"baseline": {k: v for k, v in base["ffn"][0, 0]["bytes"].items()},
                                       "candidate": {k: v for k, v in cand["ffn"][0, 0]["bytes"].items()}},
        "hp_read_write_bytes": {"baseline": base["hp"], "candidate": cand["hp"]},
        "ffn_weight_arena_bytes": {"baseline": 18*3*MATRIX, "candidate": 0, "saved": 18*3*MATRIX,
                                   "reserved_region_seven_bytes": 16},
        "native_a53_capture": native,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
