#!/usr/bin/env python3
"""Replay the separate three-worker KHH1-versus-CPU control from raw logs."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys


def main():
    p = argparse.ArgumentParser()
    p.add_argument("baseline", type=Path)
    p.add_argument("oracle_short_storage", type=Path)
    p.add_argument("oracle_holdout", type=Path)
    p.add_argument("previous_review", type=Path)
    args = p.parse_args()
    sys.path.insert(0, str(args.previous_review))
    from check_run import audit_lines, check_head, json_lines, require, read_json

    board = args.baseline / "model"
    original = json_lines(board / "runs.jsonl")
    output_hashes = {}
    oracle = read_json(args.oracle_short_storage)["prompts"] | {"holdout": read_json(args.oracle_holdout)}
    scopes = {(r, m, a) for r in (1, 2, 3) for m in ("short", "storage") for a in ("head", "cpu")}
    scopes |= {(0, "holdout", arm) for arm in ("head", "cpu")} | {(-1, "short", "head")}
    keys = [(x["round"], x["prompt"], x["arm"]) for x in original]
    require(len(keys) == len(scopes) and set(keys) == scopes, "Missing or duplicate baseline cases")
    n_decisions = 0
    observed_rates = {}
    for trial, (r, prompt, arm) in zip(original, keys, strict=True):
        stem = f"{r}-{arm}-{prompt}"
        raw = read_json(board / f"{stem}.json")
        require(all(trial[k] == v for k, v in raw.items()), f"Normalized and raw stdout differ: {stem}")
        require(trial["pinned"] and trial["batch_threads"] == raw["threads"] == 3 and not raw["eog"],
                "Unexpected CPU scope")
        expected = oracle[prompt]["response"]
        require(raw["prompt_ids"][0] == 2 and len(raw["output_ids"]) == 16
                and raw["prompt_ids"][1:] + raw["output_ids"] == expected["context"]
                and bytes.fromhex(raw["delivered_hex"]) == expected["response"].encode(), "Wrong native token")
        intervals = (raw["prefill_s"], raw["ttft_s"], raw["elapsed_s"])
        require(all(map(math.isfinite, intervals)) and 0 < intervals[0] <= intervals[1] < intervals[2],
                "Invalid application interval")
        errfile = board / f"{stem}.stderr"
        events, pfl_events, decisions = audit_lines(errfile)
        require(not pfl_events, "Unexpected PFL work in KHH1 baseline")
        lines = errfile.read_text().splitlines()
        placements = [line.split("cpus=", 1)[-1] for line in lines if line.startswith("GEMMA_POOL_WORKER ")]
        modes = [line for line in lines if line.startswith("GEMMA_POOL ")]
        require(sorted(placements) == ["0", "1", "2"] and
                modes == ["GEMMA_POOL mode=pinned members=3 poll=0 checked=3"], "CPU affinity drift")
        if arm == "head":
            fallback = check_head(events, decisions, raw)
            require(not any(fallback.values()), "Baseline head fallback occurred")
            require(all(x["checked"] == (x["calls"] if r == -1 else 0) for x in events["KHH_HOOK"]),
                    "Expected exact one out-of-timing kernel shadow")
            n_decisions += len(decisions)
        else:
            require(not (events["KHH_DMA"] or events["KHH_HOOK"] or decisions), "CPU arm used hardware head")
        if r > 0:
            observed_rates[(r, prompt, arm)] = {"app": raw["elapsed_s"],
                                               "decode": raw["elapsed_s"] - raw["ttft_s"]}
        output_hashes[stem] = hashlib.sha256(errfile.read_bytes()).hexdigest()
    arms = {}
    for arm in ("head", "cpu"):
        per_round = {quantity: [n_out / sum(observed_rates[(r, prompt, arm)][quantity]
                                           for prompt in ("short", "storage")) for r in (1, 2, 3)]
                     for quantity, n_out in (("app", 32), ("decode", 30))}
        medians = {k: statistics.median(v) for k, v in per_round.items()}
        arms[arm] = {"per_round_tokens_s": per_round, "median_tokens_s": medians}
    gains = [a/b-1 for a,b in zip(arms["head"]["per_round_tokens_s"]["app"],
                                 arms["cpu"]["per_round_tokens_s"]["app"], strict=True)]
    summary = read_json(args.baseline / "result.json")
    require(math.isclose(statistics.median(gains), summary["median_matched_improvement"]) and
            all(math.isclose(arms[arm]["median_tokens_s"]["app"], summary["arms"][arm]["median_tokens_s"])
                for arm in arms), "Independent baseline result differs from original")
    print(json.dumps({"scope": "Physical original 213 1/3 MHz KHH1 versus CPU, both pinned three workers 0-2",
                      "exact_runs": len(keys), "head_certificates": n_decisions, "arms": arms,
                      "app_paired_changes": gains, "app_paired_median": statistics.median(gains),
                      "stderr_sha256": output_hashes}, indent=2))


if __name__ == "__main__":
    main()
