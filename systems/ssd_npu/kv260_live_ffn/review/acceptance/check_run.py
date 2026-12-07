#!/usr/bin/env python3
"""Replay one combined-image KV260 application cohort from independent raw evidence."""

import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re
import statistics

from numeric import MODEL_SHA


PROMPTS = ("short", "storage", "holdout")
ARMS = ("head", "prefill")
HEAD_CALLS = {"warmup": 1, "prefill": 1, "decode": 15}
MARKS = ("PFL_LAUNCH", "PFL_APPLY", "PFL_NATIVE", "KHH_DMA", "KHH_HOOK")
ACQUISITION_PINNED = "43d497de96897eb1d6f00c08bb5a6c69b2aa215c30063713dfb59475d945739b"
ACQUISITION_SCRIPT = "live-ffn-v1/combo_trial.py"
HEX = re.compile("[0-9a-f]{64}")
INT = re.compile("-?[0-9]+")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read_json(path):
    return json.loads(path.read_text())


def json_lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def audit_lines(path):
    found = {mark: [] for mark in MARKS}
    sequence = []
    decisions = []
    for line in path.read_text().splitlines():
        mark, _, body = line.partition(" ")
        require(mark not in {"PFL_FAIL", "KHH_DMA_ERROR"}, f"Backend failure in {path.name}: {line}")
        if mark not in found and mark != "KHH_DECISION":
            continue
        entries = {}
        for token in body.split():
            name, value = token.split("=", 1)
            require(name not in entries, f"Duplicate {mark} key {name}")
            entries[name] = int(value) if INT.fullmatch(value) else value
        if mark == "KHH_DECISION":
            decisions.append(entries)
        else:
            found[mark].append(entries)
        if mark.startswith("PFL_"):
            sequence.append(mark)
    return found, sequence, decisions


def batches(n):
    return [(first, min(8, n - first)) for first in range(0, n, 8)]


def check_pfl(raw, sequence, n, enabled, verified, reference_hz):
    launch, apply, native = (raw[k] for k in MARKS[:3])
    roles = {"gate", "up"}
    if not enabled:
        require(sequence == ["PFL_NATIVE"] * 2 and {r["role"] for r in native} == roles,
                "Control must execute the two original native projections")
        require(all((r["positions"], r["native_skipped"]) == (n, 0) for r in native),
                "Unexpected control native projection")
        return
    tiles = batches(n)
    require(sequence == ["PFL_LAUNCH"] * len(tiles) + ["PFL_APPLY"] * 2,
            "Two hardware-only consumers must follow one launch per tile")
    require({r["role"] for r in apply} == roles, "Missing or duplicate gate/up consumer")
    require([r["same_pair"] for r in apply] == [0, 1], "Gate/up did not share one combined result")
    require(all((r["positions"], r["returned"], r["native_skipped"], r["dst_stride"]) ==
                (n, 2048 * n, 1, 2048 * 4) and r["act_stride"] >= 640 * 4
                and r["act_stride"] % 4 == 0 for r in apply), "Unexpected projection tensor/stride")
    require(apply[0]["act_stride"] == apply[1]["act_stride"], "Combined input strides differ")
    for tile, (first, b) in zip(launch, tiles, strict=True):
        geometry = (tile["backend"], tile["first"], tile["batch"], tile["rows"],
                    tile["outputs"], tile["checked"], tile["flags"])
        require(geometry == ("physical", first, b, 4096, b * 4096,
                             b * 4096 if verified else 0, 0), "Unexpected hardware tile geometry")
        expected_beats = 43 * b + 174080
        facts = (tile["bytes"], tile["act_beats"], tile["weight_beats"],
                 tile["result_bytes"], tile["result_words"])
        require(facts == (16 * expected_beats, 43 * b, 174080, 8 * b * 4096, 2 * b * 4096),
                "Wrong AXI or MMIO counters")
        require(tile["cycles"] >= expected_beats and
                0 < tile["device_ns"] and 0 < tile["return_ns"] and
                tile["device_ns"] + tile["return_ns"] <= tile["kernel_ns"] <=
                tile["ioctl_ns"] <= tile["submit_ns"], "Inconsistent FPGA/driver timing windows")
        if reference_hz:
            # The PS reference is read by the platform driver. The independent
            # routed clock report specifies the fixed PFL1 5/4 gear ratio.
            nominal_cycle_ns = tile["cycles"] * 1e9 / (reference_hz * 1.25)
            require(nominal_cycle_ns <= tile["device_ns"] * 1.005,
                    "Host command interval is shorter than the nominal PL cycle time")
        require((verified and tile["audit_ns"] > 0) or tile["audit_ns"] == 0,
                "Numeric oracles must run only outside timed arms")


def check_head(raw, decisions, result):
    phase_tables = []
    for key in MARKS[3:]:
        phase = {r["phase"]: r for r in raw[key]}
        require(len(raw[key]) == len(HEAD_CALLS) and set(phase) == set(HEAD_CALLS),
                f"Expected all three unchanged head phases in {key}")
        phase_tables.append(phase)
    dma, hook = phase_tables
    for phase, count in HEAD_CALLS.items():
        d, h = dma[phase], hook[phase]
        require((d["calls"], d["bytes"], d["rows"], d["flagged_calls"]) ==
                (count, count * 178259296, count * 262144, 0) and d["cycles"] > 0
                and 0 < d["driver_ns"] <= d["ioctl_ns"], "Incomplete or flagged KHH1 work")
        require(h["calls"] == count and h["errors"] == 0 and
                0 <= h["fallback"] <= count and h["certified"] + h["fallback"] == count,
                "Head decision count or status mismatch")
    require(Counter(d["phase"] for d in decisions) == HEAD_CALLS, "Missing per-token head decisions")
    consumed = [d["token"] for d in decisions if d["phase"] != "warmup"]
    for item, got in zip(consumed, result["output_ids"], strict=True):
        require(item < 0 or item == got, "Head chose a different token than the application consumed")
    for d in decisions:
        gap = d["lead_q40"] - d["runner_q40"]
        require(gap >= 0 and d["radius_q40"] >= 0 and
                (d["token"] < 0 or (gap > 2 * d["radius_q40"] and d["token"] == d["first"])),
                "Uncertified head choice")
    for phase in HEAD_CALLS:
        require(sum(d["phase"] == phase and d["token"] >= 0 for d in decisions) == hook[phase]["certified"],
                "Head decision certificates disagree with aggregate count")
    return {k: hook[k]["fallback"] for k in HEAD_CALLS}


def head_reports_equal(record, decisions, raw):
    dma = {row["phase"]: row for row in raw["KHH_DMA"]}
    hooks = {row["phase"]: row for row in raw["KHH_HOOK"]}
    return (record["head_token_decisions"] == decisions and record["head_dma"] == dma
            and record["head_decision"] == hooks)


def benchmark_plan(acquisition_sha=None):
    qual = [(0, p, "prefill", True) for p in PROMPTS]
    primary = [(r, p, arm, False) for r in (1, 2, 3) for i, p in enumerate(PROMPTS[:2])
               for arm in (ARMS if (r + i) % 2 else ARMS[::-1])]
    # The new acquisition records short qualification immediately before
    # search and the other two just before holdout, without moving any A/B pair.
    before, after = (qual[:1], qual[1:]) if acquisition_sha == ACQUISITION_PINNED else (qual, [])
    return before + primary + after + [(0, "holdout", arm, False) for arm in ARMS]


def scope_stats(runs, prompts, arm, rounds):
    rows = [runs[(r, p, arm, False)] for r in rounds for p in prompts]
    nout = sum(len(x["output_ids"]) for x in rows)
    elapsed = sum(x["elapsed_s"] for x in rows)
    tail = sum(x["elapsed_s"] - x["ttft_s"] for x in rows)
    tiles = [tile for x in rows for tile in x["pfl_launch"]]
    return {"application_tokens_per_second": nout / elapsed,
            "after_first_token_per_second": (nout - len(rows)) / tail,
            "elapsed_s": elapsed, "prefill_s": sum(x["prefill_s"] for x in rows),
            "ttft_s": sum(x["ttft_s"] for x in rows), "PFL_commands": len(tiles),
            "PFL_axi_input_bytes": sum(x["bytes"] for x in tiles),
            "PFL_mmio_result_bytes": sum(x["result_bytes"] for x in tiles),
            "PFL_mmio_read_words": sum(x["result_words"] for x in tiles),
            "PFL_clock_cycles": sum(x["cycles"] for x in tiles),
            "PFL_command_ms": sum(x["device_ns"] for x in tiles) / 1e6,
            "PFL_result_readback_ms": sum(x["return_ns"] for x in tiles) / 1e6,
            "PFL_ioctl_total_ms": sum(x["ioctl_ns"] for x in tiles) / 1e6,
            "PFL_total_submit_ms": sum(x["submit_ns"] for x in tiles) / 1e6}


def parse_time(s):
    stamp = dt.datetime.fromisoformat(s)
    require(stamp.utcoffset() == dt.timedelta(0), "UTC timestamps required")
    return stamp


def audit(args):
    captured = read_json(args.ollama)["prompts"] | {"holdout": read_json(args.holdout)}
    manifest = read_json(args.model_evidence / "manifest.json")
    require(manifest["model_sha256"] == MODEL_SHA and str(manifest["cpu_khz"]) == "1333333",
            "Wrong frozen model/CPU clock")
    require(HEX.fullmatch(manifest["firmware_sha256"]), "Firmware digest missing")
    if args.firmware_sha:
        require(manifest["firmware_sha256"] == args.firmware_sha, "Unexpected combined firmware")
    require(isinstance(manifest["software"], dict) and
            all(HEX.fullmatch(digest) for digest in manifest["software"].values()), "Missing run digests")
    for suffix, path in (("ollama.json", args.ollama), ("holdout.json", args.holdout)):
        digests = [digest for name, digest in manifest["software"].items() if name.endswith("/" + suffix)]
        require(digests == [hashlib.sha256(path.read_bytes()).hexdigest()], "Wrong frozen oracle digest")
    acquisition_sha = manifest["software"].get(ACQUISITION_SCRIPT)
    revised = acquisition_sha == ACQUISITION_PINNED
    have = json_lines(args.model_evidence / "runs.jsonl")
    keys = [(x["round"], x["prompt"], x["arm"], x["verified"]) for x in have]
    require(keys == benchmark_plan(acquisition_sha), "Incomplete, duplicate, or unrotated benchmark cohort")
    prev = parse_time(manifest["begin"])
    finish = parse_time(manifest["end"])
    records, fallback = {}, {}
    for x, (r, prompt, arm, verify) in zip(have, keys, strict=True):
        start, end = parse_time(x["started_at"]), parse_time(x["finished_at"])
        require(prev <= start < end <= finish, "Overlapping or incomplete application observations")
        prev = end
        tag = f"{r}-{prompt}-{arm}" + ("-qualify" if verify else "")
        path = args.model_evidence / (tag + ".stderr")
        if revised:
            require(x["pool"] == "pinned" and x["poll"] == 0, f"CPU affinity or poll policy drift: {tag}")
            native = read_json(path.with_suffix(".json"))
            required = {"threads", "prompt_ids", "output_ids", "delivered_hex", "eog", "prefill_s", "ttft_s", "elapsed_s"}
            require(required <= native.keys() and all(x[key] == value for key, value in native.items()),
                    f"Raw application output disagrees with normalized trial: {tag}")
        raw, sequence, decisions = audit_lines(path)
        timers = [x["prefill_s"], x["ttft_s"], x["elapsed_s"]]
        require(all(map(math.isfinite, timers)) and 0 < timers[0] <= timers[1] < timers[2] and
                x["threads"] == 4 and not x["eog"] and len(x["output_ids"]) == 16,
                f"Application interval/worker/token scope mismatch: {tag}")
        n = len(x["prompt_ids"])
        expected_n = {"short": 6, "storage": 28}.get(prompt, n)
        expected = captured[prompt]["response"]
        require(n == expected_n == expected["prompt_eval_count"] and
                expected["eval_count"] == 16 and expected["done_reason"] == "length" and
                x["prompt_ids"][0] == 2 and
                x["prompt_ids"][1:] + x["output_ids"] == expected["context"] and
                bytes.fromhex(x["delivered_hex"]) == expected["response"].encode(),
                f"Output token IDs or delivered bytes disagree with pinned oracle: {tag}")
        try:
            check_pfl(raw, sequence, n, arm == "prefill", verify, args.pfl_reference_hz)
            fallback[(r, prompt, arm, verify)] = check_head(raw, decisions, x)
            if revised:
                expected_phases = [name for name, count in HEAD_CALLS.items() for _ in range(count)]
                require([d["phase"] for d in decisions] == expected_phases and
                        all(d["token"] >= 0 for d in decisions) and head_reports_equal(x, decisions, raw),
                        f"Unmatched or fallback KHH1 decisions: {tag}")
            for short, mark in zip(("launch", "apply", "native"), MARKS[:3], strict=True):
                require(x["pfl_" + short] == raw[mark], "Normalized PFL logs and raw file disagree")
        except (KeyError, ValueError) as exc:
            raise ValueError(f"{tag}: {exc}") from exc
        records[(r, prompt, arm, verify)] = x
    cohorts = []
    for label, rounds, prompts in (("search", (1, 2, 3), PROMPTS[:2]), ("holdout", (0,), PROMPTS[2:])):
        rows = []
        for r in rounds:
            ref, cand = (scope_stats(records, prompts, arm, (r,)) for arm in ARMS)
            rows.append({"round": r, "head": ref, "head_plus_prefill": cand,
                         "paired_application_gain": ref["elapsed_s"] / cand["elapsed_s"] - 1,
                         "paired_prefill_reduction": 1 - cand["prefill_s"] / ref["prefill_s"],
                         "paired_ttft_reduction": 1 - cand["ttft_s"] / ref["ttft_s"],
                         "paired_decode_rate_gain": (cand["after_first_token_per_second"] /
                                                     ref["after_first_token_per_second"] - 1)})
            for prompt in prompts:
                require(fallback[(r, prompt, "head", False)] ==
                        fallback[(r, prompt, "prefill", False)],
                        f"Unmatched KHH1 fallback counts for {prompt}/{r}")
        paired = {k: statistics.median(x[k] for x in rows) for k in rows[0] if k.startswith("paired")}
        arm_medians = {name: statistics.median(x[name]["application_tokens_per_second"] for x in rows)
                       for name in ("head", "head_plus_prefill")}
        control_rates = [x["head"]["application_tokens_per_second"] for x in rows]
        report = {"set": label, "rounds": rows, "median_rates_tokens_per_s": arm_medians,
                  "median_paired": paired}
        if label == "search":
            gains = [x["paired_application_gain"] for x in rows]
            report["head_rate_range_fraction_of_median"] = ((max(control_rates) - min(control_rates)) /
                                                            arm_medians["head"])
            report["paired_application_gain_range"] = [min(gains), max(gains)]
            report["meets_prior_rate_criterion"] = min(gains) > 0 and statistics.median(gains) >= 0.03
        cohorts.append(report)
    return {"scope": "Matched board logs for one combined image and one fixed layer-zero FFN projection pair",
            "firmware_sha256": manifest["firmware_sha256"], "model_sha256": MODEL_SHA,
            "acquisition_sha256": acquisition_sha,
            "qualification_schedule": "interleaved_before_search_and_holdout" if revised else "before_search",
            "qualification_cases": sum(key[3] for key in keys), "timed_runs": sum(not key[3] for key in keys),
            "head_total_fallback_calls": sum(sum(x.values()) for x in fallback.values()),
            "pfl_clock_check_reference_hz": args.pfl_reference_hz,
            "scope_notes": ["Warm application inference produces 16 tokens, includes prefill and excludes image/load time.",
                            "Output data, route/clock identities, restoration and evidence hashes have separate checks."],
            "cohorts": cohorts}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model_evidence", type=Path, help="Folder containing raw model stderr and runs.jsonl")
    parser.add_argument("ollama", type=Path)
    parser.add_argument("holdout", type=Path)
    parser.add_argument("--firmware-sha")
    parser.add_argument("--pfl-reference-hz", type=int,
                        help="Measured live PL0 driver reference, used alongside route's 5/4 ratio")
    args = parser.parse_args()
    require(args.pfl_reference_hz is None or args.pfl_reference_hz > 0, "Clock reference must be positive")
    print(json.dumps(audit(args), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
