#!/usr/bin/env python3
"""Generate phase-one aggregate feedback under the frozen second-generation selection rule."""
from collections import Counter
import json
from pathlib import Path

root = Path(__file__).resolve().parent
score = json.loads((root / "primary/score.json").read_text())
labels = {c["id"]: c["family"] for c in json.loads((root / "panel/manifest.json").read_text())["cases"]}
order = ["H0", "HC", "HA"]
eligible = [m for m in order if not any(score["designs"]["all"][m]["false_alarms_by_seed"].values())]


def rank(m):
    v = score["designs"]["all"][m]
    return (-len(v["detected"]), -v["mean_detected_per_seed"], v["restricted_mean_first_edge"], order.index(m))


eligible.sort(key=rank)
if not eligible:
    raise ValueError("no eligible zero-false-alarm parent")
feedback = {"selected_parent": eligible[0], "eligible_rank": eligible, "designs": {}}
for design, methods in score["designs"].items():
    feedback["designs"][design] = {}
    for m, v in methods.items():
        feedback["designs"][design][m] = {
            "unique_detected": len(v["detected"]), "faults": v["faults"],
            "seed_counts": {s: len(ids) for s, ids in v["by_seed"].items()},
            "false_positive_observations": sum(map(len, v["false_alarms_by_seed"].values())),
            "restricted_mean_first_edge": round(v["restricted_mean_first_edge"], 4),
            "missed_families_unique": dict(Counter(labels[i] for i in v["missed"]))}
feedback["parent_schedule"] = json.loads((root / f"policies/{eligible[0]}.json").read_text())["schedule"]
print(json.dumps(feedback, indent=2))
