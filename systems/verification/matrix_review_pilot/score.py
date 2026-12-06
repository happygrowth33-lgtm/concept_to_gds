#!/usr/bin/env python3
"""Derive detected cases, false alarms, censoring, and paired differences from raw slot observations."""
import argparse
import csv
import json
from pathlib import Path
import statistics
from evaluate import ROOT, METHODS, SEEDS


def require(condition, message):
    if not condition:
        raise ValueError(message)


def case_key(row):
    return row["design"], row["id"], row["method"], row["seed"]


def audit(path, cases):
    by_key = {}
    stimuli = {}
    schedules = {m: json.loads((ROOT / "policies" / (m+".json")).read_text())["schedule"] for m in METHODS}
    for row in map(json.loads, (path / "cells.jsonl").read_text().splitlines()):
        key = case_key(row)
        design, case_id, method, seed = key
        r = row["result"]
        case = cases[case_id]
        require(key not in by_key and row["returncode"] == 0, f"duplicate or failed cell {key}")
        require(design == case["design"] == r["design"] and seed == r["seed"], f"identity {key}")
        require(r["rtl_sha256"] == case["sha256"], f"rtl {key}")
        require(r["policy"] == schedules[method], f"wrong policy {key}")
        require((r["stimulus_cycles"], r["drain_cycles"], r["checked_cycles"]) == (512, 128, 640), f"edge sum {key}")
        stimulus = r["stimulus_sha256"]
        require(len(stimulus) == 64 and stimulus == stimuli.setdefault((design, method, seed), stimulus),
                f"stimulus mismatch between RTL cases {key}")
        trace = r["trace_sha256"]
        require(len(trace) == 64, f"hash {key}")
        slots = r["slots"]
        require([s["slot"] for s in slots] == list(range(8)), f"slot IDs {key}")
        require(all(s["cycles"] == 80 and s["assertions"] >= 80 for s in slots), f"slot budget {key}")
        times = []
        for slot in slots:
            first = slot["first_failure"]
            require(bool(sum(slot["failures"].values())) == (first is not None), f"event {key}")
            if first is not None:
                require(0 <= first["cycle"] < 80, f"cycle {key}")
                times.append(80 * slot["slot"] + first["cycle"] + 1)
        require(r["status"] == ("fail" if times else "pass"), f"runner verdict {key}")
        by_key[key] = dict(detected=bool(times), time=min(times, default=640),
                           assertions=sum(s["assertions"] for s in slots),
                           runner_seconds=r["wall_seconds"], host_seconds=row["host_seconds"],
                           trace=trace)
    expected = {(c["design"], c["id"], m, s) for c in cases.values() for m in METHODS for s in SEEDS}
    require(set(by_key) == expected, "incomplete cell set")
    return by_key


def summarize(rows, cases, methods=METHODS):
    baseline = methods[0]
    result = {"designs": {}, "comparisons": {}, "gate": {}}
    designs = sorted({c["design"] for c in cases.values()})
    for design in designs + ["all"]:
        filtered = {i: c for i, c in cases.items() if c["design"] == design or design == "all"}
        positives = sorted(i for i, c in filtered.items() if c["faulty"])
        negatives = sorted(i for i, c in filtered.items() if not c["faulty"])
        result["designs"][design] = {}
        result["comparisons"][design] = {}
        def item(i, m, s):
            return rows[(cases[i]["design"], i, m, s)]
        for m in methods:
            cells = [item(i, m, s) for i in filtered for s in SEEDS]
            faulty_cells = [item(i, m, s) for i in positives for s in SEEDS]
            by_seed = {str(s): [i for i in positives if item(i, m, s)["detected"]] for s in SEEDS}
            alarms = {str(s): [i for i in negatives if item(i, m, s)["detected"]] for s in SEEDS}
            detected = sorted(set().union(*by_seed.values()))
            result["designs"][design][m] = {
                "faults": len(positives), "controls": len(negatives), "cells": len(cells),
                "detected": detected, "missed": sorted(set(positives)-set(detected)),
                "by_seed": by_seed, "false_alarms_by_seed": alarms,
                "mean_detected_per_seed": statistics.mean(map(len, by_seed.values())),
                "right_censored": sum(not c["detected"] for c in faulty_cells),
                "restricted_mean_first_edge": statistics.mean(c["time"] for c in faulty_cells),
                "assertions": sum(c["assertions"] for c in cells),
                "checked_edges": 640 * len(cells),
                "runner_seconds": sum(c["runner_seconds"] for c in cells),
                "host_seconds": sum(c["host_seconds"] for c in cells)}
        for m in methods[1:]:
            h = set(result["designs"][design][baseline]["detected"])
            v = set(result["designs"][design][m]["detected"])
            earlier = later = tied = 0
            for i in positives:
                for s in SEEDS:
                    base, candidate = item(i, baseline, s), item(i, m, s)
                    earlier += candidate["time"] < base["time"]
                    later += candidate["time"] > base["time"]
                    tied += candidate["time"] == base["time"]
            result["comparisons"][design][m] = {"won": sorted(v-h), "lost": sorted(h-v),
                "both_detected": sorted(v&h), "neither_detected": sorted(set(positives)-v-h),
                "earlier": earlier, "later": later, "same_time": tied}
    for m in methods[1:]:
        pooled = result["designs"]["all"]
        result["gate"][m] = (not any(pooled[m]["false_alarms_by_seed"].values())
            and pooled[m]["mean_detected_per_seed"] > pooled[baseline]["mean_detected_per_seed"]
            and all(result["designs"][d][m]["mean_detected_per_seed"] >=
                    result["designs"][d][baseline]["mean_detected_per_seed"] for d in designs))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    args = p.parse_args()
    cases = json.loads((ROOT / "panel/manifest.json").read_text())["cases"]
    cases_by_id = {c["id"]: c for c in cases}
    require(len(cases_by_id) == len(cases), "case IDs must be unique")
    rows = audit(args.path, cases_by_id)
    totals = summarize(rows, cases_by_id)
    if "H2" in METHODS:
        direct = summarize(rows, cases_by_id, methods=("H1", "H2"))
        totals["descendant_vs_parent"] = {"comparisons": direct["comparisons"], "gate": direct["gate"]}
    (args.path / "score.json").write_text(json.dumps(totals, indent=2) + "\n")
    with (args.path / "outcomes.csv").open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["design", "case", "faulty", "method", "seed", "detected", "first_edge", "censored", "assertions", "trace_sha256"])
        for k, v in sorted(rows.items()):
            d, case, m, s = k
            out.writerow([d, case, int(cases_by_id[case]["faulty"]), m, s, int(v["detected"]),
                          v["time"] if v["detected"] else "", int(not v["detected"]),
                          v["assertions"], v["trace"]])
    print(json.dumps(totals["gate"]))


if __name__ == "__main__":
    main()
