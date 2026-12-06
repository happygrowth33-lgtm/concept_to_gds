#!/usr/bin/env python3
"""Verify deterministic output equality and independently recompute raw first-failure scores."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def canonical(rows):
    stable = []
    for row in rows:
        result = dict(row["result"])
        result.pop("wall_seconds")
        stable.append((row["id"], row["method"], row["seed"], row["returncode"], result))
    return json.dumps(sorted(stable), sort_keys=True, separators=(",", ":")).encode()


def verify(primary, replay):
    records = lambda path: [json.loads(line) for line in (path/"cells.jsonl").read_text().splitlines()]
    original, repeated = records(primary), records(replay)
    normalized = canonical(original)
    if normalized != canonical(repeated):
        raise ValueError("Stable simulator results differ between the two evaluations")
    labels = {c["id"]: c for c in json.loads((ROOT/"panel/manifest.json").read_text())["cases"]}
    by_seed = {}
    alarms = {}
    for cell in repeated:
        design, key, method, seed = (cell[k] for k in ("design", "id", "method", "seed"))
        if cell["result"]["first_failure_slot"] is None:
            continue
        store = by_seed if labels[key]["faulty"] else alarms
        for group in ("all", design):
            store.setdefault((group, method, seed), set()).add(key)
    scores = json.loads((primary/"score.json").read_text())
    for group, methods in scores["designs"].items():
        for method, score in methods.items():
            union = set()
            for seed in (17,29,43):
                found = by_seed.get((group, method, seed), set())
                union.update(found)
                if found != set(score["by_seed"][str(seed)]):
                    raise ValueError("Independent seed-level fault score mismatch")
                if alarms.get((group, method, seed), set()) != set(score["false_alarms_by_seed"][str(seed)]):
                    raise ValueError("Independent seed-level false alarm mismatch")
            if union != set(score["detected"]):
                raise ValueError("Independent distinct fault score mismatch")
    csv1, csv2 = [(p/"outcomes.csv").read_bytes() for p in (primary,replay)]
    if csv1 != csv2:
        raise ValueError("Detailed deterministic outcomes disagree")
    return {"cells": len(repeated), "compared_edges": sum(x["result"]["checked_cycles"] for x in repeated),
            "stable_results_sha256": hashlib.sha256(normalized).hexdigest(),
            "outcomes_csv_sha256": hashlib.sha256(csv1).hexdigest(),
            "independent_fault_and_control_score_match": True}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("primary", type=Path)
    ap.add_argument("replay", type=Path)
    args = ap.parse_args()
    print(json.dumps(verify(args.primary, args.replay), indent=2))
