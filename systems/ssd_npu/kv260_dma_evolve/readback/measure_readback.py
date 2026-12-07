#!/usr/bin/env python3
"""Deterministic offline DMA output readback measurement for KV260 PFL1 Gen1/Gen2/Gen3.

Reads frozen Gen1 runs.jsonl (and optional Gen1 raw group files) plus, when available,
complete Gen2 and Gen3 raw group directories (runs.jsonl, manifest.json, *.stderr, *.json).
Performs zero board, network, RTL, or Vivado operations.
"""

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

GEN1_CANONICAL_SHA256 = "7af0e7e3f84ed79149c6e0d5afff835144ded66e604fffc560715f0967364f22"
PROMPTS = {"short": 6, "storage": 28, "holdout": 19}
PFL_CLOCK_HZ = 125_000_000
NS_PER_PFL_CYCLE = 8  # 1 / 125 MHz = 8 ns exact


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def portable_path(path):
    """Render path without embedding host-specific user home prefixes."""
    s = str(Path(path).resolve())
    home = str(Path.home().resolve())
    worktree_root = str(Path(__file__).resolve().parents[4])
    repo_root = str(Path(__file__).resolve().parents[6])
    for prefix in (worktree_root + "/", repo_root + "/", home + "/"):
        if s.startswith(prefix):
            return s[len(prefix):]
    return s


def parse_tag_lines(text, tag):
    rows = []
    prefix = tag + " "
    for line in text.splitlines():
        if line.startswith(prefix):
            item = {}
            for part in line.split()[1:]:
                k, v = part.split("=", 1)
                require(k not in item, f"duplicate field {k} in {tag}")
                item[k] = int(v) if re.fullmatch(r"-?\d+", v) else v
            rows.append(item)
    return rows


def rate_mb_s(byte_count, duration_ns):
    """Decimal MB/s (10^6 B/s): bytes / (ns * 1e-9) / 1e6 = bytes * 1e3 / ns."""
    if byte_count == 0 or duration_ns == 0:
        return None
    return (byte_count * 1000.0) / duration_ns


def rate_mib_s(byte_count, duration_ns):
    """Binary MiB/s (2^20 B/s)."""
    if byte_count == 0 or duration_ns == 0:
        return None
    return (byte_count * 1_000_000_000.0) / (duration_ns * 1_048_576.0)


def expected_tile_batches(positions):
    return [(first, min(8, positions - first)) for first in range(0, positions, 8)]


def verify_and_summarize_ffn_tiles(prompt, transport_expect, launches, returns, layered):
    n = PROMPTS[prompt]
    batches = expected_tile_batches(n)
    if not launches and not returns:
        return {
            "tile_count": 0,
            "active_ffn_layers": 0,
            "result_bytes": 0,
            "dma_write_bytes": 0,
            "pio_words": 0,
            "pio_bytes": 0,
            "b_responses": 0,
            "cycles": 0,
            "out_copy_ns": 0,
            "device_ns": 0,
            "return_ns": 0,
            "kernel_ns": 0,
            "kernel_other_ns": 0,
            "ioctl_ns": 0,
            "submit_ns": 0,
            "stage_ns": 0,
            "convert_ns": 0,
            "out_copy_rate_mb_s": None,
            "out_copy_rate_mib_s": None,
            "first_tile": None,
            "steady_tiles": None,
        }

    require(len(launches) == len(returns), "mismatched PFL_LAUNCH and PFL_RETURN counts")
    tiles_per_layer = len(batches)
    require(len(launches) % tiles_per_layer == 0, "FFN tile count not divisible by prompt tiles")
    layer_count = len(launches) // tiles_per_layer

    if layered:
        expected_schedule = [
            (layer, first, b) for layer in range(layer_count) for first, b in batches
        ]
        actual_l = [(x["layer"], x["first"], x["batch"]) for x in launches]
        actual_r = [(y["layer"], y["first"], y["batch"]) for y in returns]
        require(actual_l == expected_schedule and actual_r == expected_schedule,
                "FFN layered tile schedule mismatch")
    else:
        require(layer_count == 1, "unlayered Gen1 FFN expects exactly 1 active layer")
        actual_l = [(x["first"], x["batch"]) for x in launches]
        actual_r = [(y["first"], y["batch"]) for y in returns]
        require(actual_l == batches and actual_r == batches, "Gen1 tile schedule mismatch")

    totals = defaultdict(int)
    first_tile_info = None
    steady_bytes = 0
    steady_out_copy_ns = 0
    steady_count = 0

    for idx, (x, y) in enumerate(zip(launches, returns)):
        b = x["batch"]
        payload = 4096 * b * 8
        transport = y["transport"]
        require(transport == transport_expect, f"expected transport {transport_expect}, got {transport}")
        require(x["backend"] == "physical" and x["rows"] == 4096 and x["outputs"] == 4096 * b,
                "invalid FFN launch geometry")
        require(x["result_bytes"] == payload, "PFL_LAUNCH.result_bytes != 4096*batch*8")
        require(y["write_fault"] == 0 and x["flags"] == 0, "nonzero fault or flag")

        if transport == "dma":
            require(y["write_bytes"] == payload and y["pio_words"] == 0 and x["result_words"] == 0,
                    "DMA byte/word accounting mismatch")
            require(payload // 256 <= y["b_responses"] <= payload // 16,
                    "DMA B_RESPONSES outside valid AXI burst bounds")
        else:
            require(transport == "mmio", f"unknown transport {transport}")
            require(y["write_bytes"] == 0 and y["b_responses"] == 0,
                    "unexpected DMA write counters in MMIO mode")
            require(y["pio_words"] == 8192 * b and x["result_words"] == 8192 * b,
                    "MMIO 32-bit word count mismatch")

        kernel_other = x["kernel_ns"] - x["device_ns"] - x["return_ns"] - y["out_copy_ns"]
        require(x["device_ns"] > 0 and y["out_copy_ns"] > 0 and x["return_ns"] >= 0,
                "nonpositive FFN timing counter")
        require(kernel_other >= 0 and x["kernel_ns"] <= x["ioctl_ns"] <= x["submit_ns"],
                "nested kernel/ioctl/submit timing boundary violated")

        totals["result_bytes"] += x["result_bytes"]
        totals["dma_write_bytes"] += y["write_bytes"]
        totals["pio_words"] += y["pio_words"]
        totals["pio_bytes"] += y["pio_words"] * 4
        totals["b_responses"] += y["b_responses"]
        totals["cycles"] += x["cycles"]
        totals["out_copy_ns"] += y["out_copy_ns"]
        totals["device_ns"] += x["device_ns"]
        totals["return_ns"] += x["return_ns"]
        totals["kernel_ns"] += x["kernel_ns"]
        totals["kernel_other_ns"] += kernel_other
        totals["ioctl_ns"] += x["ioctl_ns"]
        totals["submit_ns"] += x["submit_ns"]
        totals["stage_ns"] += x["stage_ns"]
        totals["convert_ns"] += x["convert_ns"]

        if idx == 0:
            first_tile_info = {
                "batch": b,
                "bytes": payload,
                "out_copy_ns": y["out_copy_ns"],
                "rate_mb_s": rate_mb_s(payload, y["out_copy_ns"]),
                "rate_mib_s": rate_mib_s(payload, y["out_copy_ns"]),
            }
        else:
            steady_count += 1
            steady_bytes += payload
            steady_out_copy_ns += y["out_copy_ns"]

    steady_info = None
    if steady_count > 0:
        steady_info = {
            "tile_count": steady_count,
            "bytes": steady_bytes,
            "out_copy_ns": steady_out_copy_ns,
            "rate_mb_s": rate_mb_s(steady_bytes, steady_out_copy_ns),
            "rate_mib_s": rate_mib_s(steady_bytes, steady_out_copy_ns),
        }

    return {
        "tile_count": len(launches),
        "active_ffn_layers": layer_count,
        **totals,
        "out_copy_rate_mb_s": rate_mb_s(totals["result_bytes"], totals["out_copy_ns"]),
        "out_copy_rate_mib_s": rate_mib_s(totals["result_bytes"], totals["out_copy_ns"]),
        "first_tile": first_tile_info,
        "steady_tiles": steady_info,
    }


def verify_and_summarize_qkv_tiles(prompt, qkv_layers, qkv_launches):
    n = PROMPTS[prompt]
    batches = expected_tile_batches(n)
    expected_schedule = [
        (layer, first, b) for layer in range(qkv_layers) for first, b in batches
    ]
    actual = [(v["layer"], v["first"], v["batch"]) for v in qkv_launches]
    require(actual == expected_schedule, "QKV tile schedule mismatch")
    if not qkv_launches:
        return {
            "tile_count": 0,
            "active_qkv_layers": 0,
            "dma_write_bytes": 0,
            "b_responses": 0,
            "cycles": 0,
            "fabric_ns_at_125mhz": 0,
            "ioctl_ns": 0,
            "ioctl_minus_fabric_ns": 0,
            "stage_ns": 0,
            "convert_ns": 0,
            "out_copy_ns_directly_logged": False,
            "post_fabric_ioctl_bound_mb_s": None,
            "post_fabric_ioctl_bound_mib_s": None,
        }

    write_bytes = 0
    b_responses = 0
    cycles = 0
    ioctl_ns = 0
    stage_ns = 0
    convert_ns = 0
    for v in qkv_launches:
        b = v["batch"]
        payload = 1536 * b * 8
        require(v["backend"] == "physical" and v["rows"] == 1536 and v["flags"] == 0,
                "invalid QKV launch geometry")
        require(v["write_bytes"] == payload, "QKV write_bytes != 1536*batch*8")
        require((payload + 255) // 256 <= v["b_responses"] <= payload // 16,
                "QKV B_RESPONSES out of bounds")
        fabric_ns = v["cycles"] * NS_PER_PFL_CYCLE
        require(v["cycles"] > 0 and v["ioctl_ns"] > fabric_ns,
                "QKV ioctl_ns must exceed 125 MHz fabric execution time")
        write_bytes += payload
        b_responses += v["b_responses"]
        cycles += v["cycles"]
        ioctl_ns += v["ioctl_ns"]
        stage_ns += v["stage_ns"]
        convert_ns += v["convert_ns"]

    fabric_total_ns = cycles * NS_PER_PFL_CYCLE
    residual_ns = ioctl_ns - fabric_total_ns
    return {
        "tile_count": len(qkv_launches),
        "active_qkv_layers": qkv_layers,
        "dma_write_bytes": write_bytes,
        "b_responses": b_responses,
        "cycles": cycles,
        "fabric_ns_at_125mhz": fabric_total_ns,
        "ioctl_ns": ioctl_ns,
        "ioctl_minus_fabric_ns": residual_ns,
        "stage_ns": stage_ns,
        "convert_ns": convert_ns,
        "out_copy_ns_directly_logged": False,
        "post_fabric_ioctl_bound_mb_s": rate_mb_s(write_bytes, residual_ns),
        "post_fabric_ioctl_bound_mib_s": rate_mib_s(write_bytes, residual_ns),
    }


def summarize_group_medians(requests):
    """Compute medians across timed requests grouped by (prompt, arm)."""
    grouped = defaultdict(list)
    for req in requests:
        if req["round"] >= 1:
            grouped[(req["prompt"], req["arm"])].append(req)

    out = {}
    for (prompt, arm), items in sorted(grouped.items()):
        out.setdefault(prompt, {})[arm] = {
            "sample_count": len(items),
            "requested_layers": items[0]["requested_layers"],
            "active_ffn_layers": items[0]["active_ffn_layers"],
            "active_qkv_layers": items[0]["active_qkv_layers"],
            "ffn_result_bytes": items[0]["ffn"]["result_bytes"],
            "ffn_dma_write_bytes": items[0]["ffn"]["dma_write_bytes"],
            "qkv_dma_write_bytes": items[0]["qkv"]["dma_write_bytes"],
            "total_dma_write_bytes": items[0]["total_dma_write_bytes"],
            "median_ffn_out_copy_ns": median(x["ffn"]["out_copy_ns"] for x in items),
            "median_ffn_out_copy_ms": median(x["ffn"]["out_copy_ns"] for x in items) / 1e6,
            "median_ffn_out_copy_rate_mb_s": (
                median(x["ffn"]["out_copy_rate_mb_s"] for x in items)
                if items[0]["ffn"]["result_bytes"] > 0 else None
            ),
            "median_ffn_out_copy_rate_mib_s": (
                median(x["ffn"]["out_copy_rate_mib_s"] for x in items)
                if items[0]["ffn"]["result_bytes"] > 0 else None
            ),
            "median_steady_tile_rate_mb_s": (
                median(x["ffn"]["steady_tiles"]["rate_mb_s"] for x in items)
                if items[0]["ffn"]["steady_tiles"] is not None else None
            ),
            "median_steady_tile_rate_mib_s": (
                median(x["ffn"]["steady_tiles"]["rate_mib_s"] for x in items)
                if items[0]["ffn"]["steady_tiles"] is not None else None
            ),
            "median_qkv_ioctl_minus_fabric_ns": (
                median(x["qkv"]["ioctl_minus_fabric_ns"] for x in items)
                if items[0]["active_qkv_layers"] > 0 else 0
            ),
            "median_prefill_s": median(x["prefill_s"] for x in items),
            "median_ttft_s": median(x["ttft_s"] for x in items),
            "median_elapsed_s": median(x["elapsed_s"] for x in items),
            "median_delivered_tok_per_s": median(x["delivered_tok_per_s"] for x in items),
            "median_post_first_tok_per_s": median(x["post_first_tok_per_s"] for x in items),
            "median_out_copy_share_of_prefill": median(x["out_copy_share_of_prefill"] for x in items),
            "median_out_copy_share_of_elapsed": median(x["out_copy_share_of_elapsed"] for x in items),
        }
    return out


def summarize_paired_rounds(requests, arms, cacheable_rate_b_per_ns):
    """Compute actual round throughput (32 / (short + storage)) and ceteris-paribus readback bounds."""
    by_key = {}
    rounds = sorted({r["round"] for r in requests if r["round"] >= 1})
    for r in requests:
        if r["round"] >= 1:
            by_key[(r["round"], r["prompt"], r["arm"])] = r

    arm_summaries = {}
    for arm in arms:
        round_rows = []
        for rnd in rounds:
            short_r = by_key[(rnd, "short", arm)]
            storage_r = by_key[(rnd, "storage", arm)]
            pair = (short_r, storage_r)
            elapsed_sum = sum(x["elapsed_s"] for x in pair)
            tail_sum = sum(x["elapsed_s"] - x["ttft_s"] for x in pair)
            ffn_out_copy_ns = sum(x["ffn"]["out_copy_ns"] for x in pair)
            total_dma_bytes = sum(x["total_dma_write_bytes"] for x in pair)
            qkv_res_ns = sum(x["qkv"]["ioctl_minus_fabric_ns"] for x in pair)

            # Speculative bound 1: eliminating metered FFN out_copy_ns completely (ceteris paribus).
            zero_ffn_copy_s = elapsed_sum - (ffn_out_copy_ns * 1e-9)
            # Speculative bound 2: replacing metered FFN MT_NORMAL_NC copy with measured cacheable copy rate.
            ffn_dma_bytes = sum(x["ffn"]["dma_write_bytes"] for x in pair)
            modeled_cacheable_ns = (ffn_dma_bytes / cacheable_rate_b_per_ns) if ffn_dma_bytes > 0 else 0.0
            saved_cacheable_ns = max(0.0, ffn_out_copy_ns - modeled_cacheable_ns) if ffn_dma_bytes > 0 else 0.0
            cacheable_ffn_copy_s = elapsed_sum - (saved_cacheable_ns * 1e-9)
            # Speculative bound 3 (for Gen3 QKV): eliminating FFN out_copy_ns + QKV post-fabric residual.
            zero_all_readback_s = elapsed_sum - ((ffn_out_copy_ns + qkv_res_ns) * 1e-9)

            round_rows.append({
                "round": rnd,
                "actual_delivered_tok_per_s": 32.0 / elapsed_sum,
                "actual_post_first_tok_per_s": 30.0 / tail_sum,
                "round_elapsed_s": elapsed_sum,
                "round_ffn_out_copy_ms": ffn_out_copy_ns / 1e6,
                "round_total_dma_write_bytes": total_dma_bytes,
                "speculative_zero_ffn_out_copy_tok_per_s": 32.0 / zero_ffn_copy_s,
                "speculative_cacheable_ffn_out_copy_tok_per_s": 32.0 / cacheable_ffn_copy_s,
                "speculative_zero_ffn_and_qkv_post_fabric_tok_per_s": 32.0 / zero_all_readback_s,
            })

        actual_med = median(r["actual_delivered_tok_per_s"] for r in round_rows)
        zero_med = median(r["speculative_zero_ffn_out_copy_tok_per_s"] for r in round_rows)
        cache_med = median(r["speculative_cacheable_ffn_out_copy_tok_per_s"] for r in round_rows)
        zero_all_med = median(r["speculative_zero_ffn_and_qkv_post_fabric_tok_per_s"] for r in round_rows)
        arm_summaries[arm] = {
            "round_count": len(rounds),
            "median_actual_delivered_tok_per_s": actual_med,
            "median_actual_post_first_tok_per_s": median(r["actual_post_first_tok_per_s"] for r in round_rows),
            "median_round_ffn_out_copy_ms": median(r["round_ffn_out_copy_ms"] for r in round_rows),
            "speculative_ceteris_paribus": {
                "zero_ffn_out_copy_median_tok_per_s": zero_med,
                "zero_ffn_out_copy_rel_gain": (zero_med / actual_med) - 1.0,
                "cacheable_ffn_out_copy_median_tok_per_s": cache_med,
                "cacheable_ffn_out_copy_rel_gain": (cache_med / actual_med) - 1.0,
                "zero_ffn_plus_qkv_post_fabric_median_tok_per_s": zero_all_med,
                "zero_ffn_plus_qkv_post_fabric_rel_gain": (zero_all_med / actual_med) - 1.0,
            },
            "rounds": round_rows,
        }
    return arm_summaries


def resolve_model_dir(path):
    if (path / "runs.jsonl").is_file():
        return path
    if (path / "model" / "runs.jsonl").is_file():
        return path / "model"
    return None


def gen1_label(rnd, prompt, arm, verified):
    return f"{rnd}-{prompt}-{arm}" + ("-qualify" if verified else "")


def analyze_gen1(runs_path, raw_dir=None):
    raw = runs_path.read_bytes()
    digest = sha256_bytes(raw)
    records = [json.loads(line) for line in raw.splitlines()]
    require(len(records) == 42, f"expected 42 Gen1 receipts, got {len(records)}")

    requests = []
    raw_stderr_checked = 0
    raw_file_digests = {}

    for line_no, r in enumerate(records, 1):
        arm = r["arm"]
        prompt = r["prompt"]
        rnd = r["round"]
        verified = r["verified"]
        label = gen1_label(rnd, prompt, arm, verified)

        launches = r["pfl_launch"]
        returns = r["pfl_return"]

        if raw_dir is not None:
            err_path = raw_dir / f"{label}.stderr"
            if err_path.is_file():
                err_bytes = err_path.read_bytes()
                raw_file_digests[err_path.name] = sha256_bytes(err_bytes)
                err_text = err_bytes.decode("utf-8")
                parsed_l = parse_tag_lines(err_text, "PFL_LAUNCH")
                parsed_r = parse_tag_lines(err_text, "PFL_RETURN")
                require(parsed_l == launches and parsed_r == returns,
                        f"Gen1 raw stderr {err_path.name} disagrees with runs.jsonl line {line_no}")
                raw_stderr_checked += 1

        if arm == "native":
            require(not launches and not returns, "unexpected PFL tiles in Gen1 native arm")
            ffn = verify_and_summarize_ffn_tiles(prompt, "native", [], [], layered=False)
        else:
            ffn = verify_and_summarize_ffn_tiles(prompt, arm, launches, returns, layered=False)

        qkv = verify_and_summarize_qkv_tiles(prompt, 0, [])
        elapsed_s = r["elapsed_s"]
        prefill_s = r["prefill_s"]
        ttft_s = r["ttft_s"]
        require(0 < prefill_s <= ttft_s < elapsed_s, "invalid Gen1 request time boundary")

        requests.append({
            "line": line_no,
            "label": label,
            "round": rnd,
            "prompt": prompt,
            "positions": PROMPTS[prompt],
            "arm": arm,
            "verified": verified,
            "quiet": r["host_before"]["quiet"],
            "requested_layers": 0 if arm == "native" else 1,
            "active_ffn_layers": ffn["active_ffn_layers"],
            "active_qkv_layers": 0,
            "total_dma_write_bytes": ffn["dma_write_bytes"],
            "prefill_s": prefill_s,
            "ttft_s": ttft_s,
            "elapsed_s": elapsed_s,
            "delivered_tok_per_s": 16.0 / elapsed_s,
            "post_first_tok_per_s": 15.0 / (elapsed_s - ttft_s),
            "out_copy_share_of_prefill": (ffn["out_copy_ns"] * 1e-9) / prefill_s,
            "out_copy_share_of_elapsed": (ffn["out_copy_ns"] * 1e-9) / elapsed_s,
            "ffn": ffn,
            "qkv": qkv,
        })

    by_prompt_arm = summarize_group_medians(requests)
    # Measured cacheable kernel copy_to_user reference rate from Gen1 storage MMIO median:
    mmio_storage_rate_mb_s = by_prompt_arm["storage"]["mmio"]["median_ffn_out_copy_rate_mb_s"]
    cacheable_b_per_ns = mmio_storage_rate_mb_s / 1000.0

    paired_rounds = summarize_paired_rounds(requests, ("native", "mmio", "dma"), cacheable_b_per_ns)

    # Holdout single-request summary
    holdout = {
        r["arm"]: {
            "verified": r["verified"],
            "ffn_out_copy_ns": r["ffn"]["out_copy_ns"],
            "ffn_out_copy_ms": r["ffn"]["out_copy_ns"] / 1e6,
            "ffn_result_bytes": r["ffn"]["result_bytes"],
            "ffn_dma_write_bytes": r["ffn"]["dma_write_bytes"],
            "out_copy_rate_mb_s": r["ffn"]["out_copy_rate_mb_s"],
            "out_copy_rate_mib_s": r["ffn"]["out_copy_rate_mib_s"],
            "delivered_tok_per_s": r["delivered_tok_per_s"],
        }
        for r in requests
        if r["prompt"] == "holdout" and not r["verified"]
    }

    return {
        "available": True,
        "source_runs_jsonl": portable_path(runs_path),
        "runs_jsonl_sha256": digest,
        "matches_canonical_gen1_sha256": digest == GEN1_CANONICAL_SHA256,
        "raw_stderr_files_cross_checked": raw_stderr_checked,
        "raw_stderr_sha256": raw_file_digests,
        "request_count": len(requests),
        "timed_medians_by_prompt_and_arm": by_prompt_arm,
        "holdout_unverified_by_arm": holdout,
        "paired_round_throughput_and_bounds": paired_rounds,
        "per_request": requests,
    }, cacheable_b_per_ns


def analyze_gen2(gen2_path, cacheable_b_per_ns):
    model_dir = resolve_model_dir(gen2_path)
    if model_dir is None:
        return {"available": False, "reason": f"no runs.jsonl under {gen2_path}"}
    manifest_path = model_dir / "manifest.json"
    if not manifest_path.is_file():
        return {"available": False, "reason": f"missing manifest.json in {model_dir}"}
    manifest = json.loads(manifest_path.read_text())
    if "end" not in manifest:
        return {"available": False, "reason": f"Gen2 collector run incomplete (no 'end' in {manifest_path})"}

    runs_path = model_dir / "runs.jsonl"
    raw = runs_path.read_bytes()
    records = [json.loads(line) for line in raw.splitlines()]
    require(len(records) == 32, f"expected 32 complete Gen2 receipts, got {len(records)}")

    requests = []
    raw_file_digests = {}
    raw_stderr_checked = 0

    for line_no, r in enumerate(records, 1):
        rnd = r["round"]
        prompt = r["prompt"]
        depth = r["requested_layers"]
        verified = r["verified"]
        arm = r["arm"]
        require(arm == f"L{depth}", f"Gen2 arm/depth mismatch: {arm} vs {depth}")
        label = f"{rnd}-{prompt}-L{depth}" + ("-qualify" if verified else "")

        err_path = model_dir / f"{label}.stderr"
        json_path = model_dir / f"{label}.json"
        launches = r["pfl_launch"]
        returns = r["pfl_return"]

        if err_path.is_file():
            err_bytes = err_path.read_bytes()
            raw_file_digests[err_path.name] = sha256_bytes(err_bytes)
            err_text = err_bytes.decode("utf-8")
            parsed_l = parse_tag_lines(err_text, "PFL_LAUNCH")
            parsed_r = parse_tag_lines(err_text, "PFL_RETURN")
            require(parsed_l == launches and parsed_r == returns,
                    f"Gen2 raw stderr {err_path.name} disagrees with runs.jsonl line {line_no}")
            raw_stderr_checked += 1
        if json_path.is_file():
            raw_file_digests[json_path.name] = sha256_file(json_path)

        expected_active = min(depth, 17)
        require(r["actual_layers"] == list(range(expected_active)),
                f"Gen2 actual_layers mismatch for depth={depth}")
        if expected_active == 0:
            require(not launches and not returns, "unexpected PFL tiles in Gen2 L0 arm")
            ffn = verify_and_summarize_ffn_tiles(prompt, "native", [], [], layered=True)
        else:
            ffn = verify_and_summarize_ffn_tiles(prompt, "dma", launches, returns, layered=True)
            require(ffn["active_ffn_layers"] == expected_active, "Gen2 active FFN layer count mismatch")

        qkv = verify_and_summarize_qkv_tiles(prompt, 0, [])
        elapsed_s = r["elapsed_s"]
        prefill_s = r["prefill_s"]
        ttft_s = r["ttft_s"]
        require(0 < prefill_s <= ttft_s < elapsed_s, "invalid Gen2 request time boundary")

        requests.append({
            "line": line_no,
            "label": label,
            "round": rnd,
            "prompt": prompt,
            "positions": PROMPTS[prompt],
            "arm": arm,
            "verified": verified,
            "quiet": r["host_before"]["quiet"],
            "requested_layers": depth,
            "active_ffn_layers": ffn["active_ffn_layers"],
            "active_qkv_layers": 0,
            "total_dma_write_bytes": ffn["dma_write_bytes"],
            "prefill_s": prefill_s,
            "ttft_s": ttft_s,
            "elapsed_s": elapsed_s,
            "delivered_tok_per_s": 16.0 / elapsed_s,
            "post_first_tok_per_s": 15.0 / (elapsed_s - ttft_s),
            "out_copy_share_of_prefill": (ffn["out_copy_ns"] * 1e-9) / prefill_s,
            "out_copy_share_of_elapsed": (ffn["out_copy_ns"] * 1e-9) / elapsed_s,
            "ffn": ffn,
            "qkv": qkv,
        })

    by_prompt_arm = summarize_group_medians(requests)
    paired_rounds = summarize_paired_rounds(requests, ("L0", "L1", "L4", "L18"), cacheable_b_per_ns)
    holdout = {
        r["arm"]: {
            "active_ffn_layers": r["active_ffn_layers"],
            "ffn_out_copy_ns": r["ffn"]["out_copy_ns"],
            "ffn_out_copy_ms": r["ffn"]["out_copy_ns"] / 1e6,
            "ffn_dma_write_bytes": r["ffn"]["dma_write_bytes"],
            "out_copy_rate_mb_s": r["ffn"]["out_copy_rate_mb_s"],
            "out_copy_rate_mib_s": r["ffn"]["out_copy_rate_mib_s"],
            "delivered_tok_per_s": r["delivered_tok_per_s"],
        }
        for r in requests
        if r["prompt"] == "holdout" and not r["verified"]
    }

    return {
        "available": True,
        "source_dir": portable_path(model_dir),
        "manifest_sha256": sha256_file(manifest_path),
        "runs_jsonl_sha256": sha256_bytes(raw),
        "raw_stderr_files_cross_checked": raw_stderr_checked,
        "raw_group_file_sha256": raw_file_digests,
        "request_count": len(requests),
        "timed_medians_by_prompt_and_layers": by_prompt_arm,
        "holdout_unverified_by_layers": holdout,
        "paired_round_throughput_and_bounds": paired_rounds,
        "per_request": requests,
    }


def analyze_gen3(gen3_path, cacheable_b_per_ns):
    model_dir = resolve_model_dir(gen3_path)
    if model_dir is None:
        return {"available": False, "reason": f"no runs.jsonl under {gen3_path}"}
    manifest_path = model_dir / "manifest.json"
    if not manifest_path.is_file():
        return {"available": False, "reason": f"missing manifest.json in {model_dir}"}
    manifest = json.loads(manifest_path.read_text())
    rejection_path = model_dir.parent / "rejection.json"
    if not rejection_path.is_file():
        rejection_path = gen3_path / "rejection.json"

    runs_path = model_dir / "runs.jsonl"
    raw = runs_path.read_bytes()
    records = [json.loads(line) for line in raw.splitlines() if line.strip()]

    # Case A: Qualification-rejected physical raw group capture (rejection.json present).
    if "end" not in manifest and rejection_path.is_file():
        rejection = json.loads(rejection_path.read_text())
        raw_file_digests = {}
        requests = []
        by_label_record = {}
        for r in records:
            lbl = (
                f"{r['round']}-{r['prompt']}-q{r['qkv_layers']}-{r['converter']}"
                + ("-qualify" if r["qualify"] else "")
            )
            by_label_record[lbl] = r

        stderr_files = sorted(model_dir.glob("*.stderr"))
        require(len(stderr_files) >= len(records) and len(stderr_files) > 0,
                "missing raw stderr group files in qualification-rejected Gen3 capture")

        label_re = re.compile(r"^(\d+)-(short|storage|holdout)-q(\d+)-(scalar|neon)(-qualify)?$")
        for line_no, err_path in enumerate(stderr_files, 1):
            label = err_path.stem
            m = label_re.match(label)
            require(m is not None, f"unrecognized Gen3 raw group filename {err_path.name}")
            rnd = int(m.group(1))
            prompt = m.group(2)
            qkv_layers = int(m.group(3))
            converter = m.group(4)
            qualify = m.group(5) == "-qualify"
            arm = f"q{qkv_layers}-{converter}"

            json_path = model_dir / f"{label}.json"
            require(json_path.is_file(), f"missing matching {json_path.name}")
            err_bytes = err_path.read_bytes()
            err_sha = sha256_bytes(err_bytes)
            out_sha = sha256_file(json_path)
            raw_file_digests[err_path.name] = err_sha
            raw_file_digests[json_path.name] = out_sha

            out_data = json.loads(json_path.read_text())
            err_text = err_bytes.decode("utf-8")
            pfl_launches = parse_tag_lines(err_text, "PFL_LAUNCH")
            pfl_returns = parse_tag_lines(err_text, "PFL_RETURN")
            qkv_launches = parse_tag_lines(err_text, "QKV_LAUNCH")

            ffn = verify_and_summarize_ffn_tiles(prompt, "dma", pfl_launches, pfl_returns, layered=True)
            require(ffn["active_ffn_layers"] == 17,
                    "Gen3 raw group expects PFL_LAYERS=18 -> 17 active FFN layers")
            qkv = verify_and_summarize_qkv_tiles(prompt, qkv_layers, qkv_launches)

            if label in by_label_record:
                rec = by_label_record[label]
                require(err_sha == rec["stderr_sha256"] and out_sha == rec["stdout_sha256"],
                        f"Gen3 raw group digest mismatch against runs.jsonl on {label}")
                require(ffn["tile_count"] == rec["counts"]["PFL"]["tiles"] and
                        ffn["cycles"] == rec["counts"]["PFL"]["cycles"] and
                        ffn["ioctl_ns"] == rec["counts"]["PFL"]["ioctl_ns"],
                        f"Gen3 FFN raw stderr totals disagree with runs.jsonl on {label}")
                require(qkv["tile_count"] == rec["counts"]["QKV"]["tiles"] and
                        qkv["cycles"] == rec["counts"]["QKV"]["cycles"] and
                        qkv["ioctl_ns"] == rec["counts"]["QKV"]["ioctl_ns"],
                        f"Gen3 QKV raw stderr totals disagree with runs.jsonl on {label}")
            elif label == rejection.get("trial"):
                require(err_sha == rejection["stderr_sha256"],
                        f"rejection.json stderr_sha256 mismatch on {label}")

            elapsed_s = out_data["elapsed_s"]
            prefill_s = out_data["prefill_s"]
            ttft_s = out_data["ttft_s"]
            require(0 < prefill_s <= ttft_s < elapsed_s, "invalid Gen3 raw group time boundary")
            total_dma_bytes = ffn["dma_write_bytes"] + qkv["dma_write_bytes"]

            requests.append({
                "line": line_no,
                "in_runs_jsonl": label in by_label_record,
                "label": label,
                "round": rnd,
                "prompt": prompt,
                "positions": PROMPTS[prompt],
                "arm": arm,
                "converter": converter,
                "verified": qualify,
                "requested_layers": 18,
                "active_ffn_layers": 17,
                "active_qkv_layers": qkv_layers,
                "total_dma_write_bytes": total_dma_bytes,
                "prefill_s": prefill_s,
                "ttft_s": ttft_s,
                "elapsed_s": elapsed_s,
                "delivered_tok_per_s_with_audit_enabled": 16.0 / elapsed_s,
                "post_first_tok_per_s": 15.0 / (elapsed_s - ttft_s),
                "out_copy_share_of_prefill": (ffn["out_copy_ns"] * 1e-9) / prefill_s,
                "out_copy_share_of_elapsed": (ffn["out_copy_ns"] * 1e-9) / elapsed_s,
                "ffn": ffn,
                "qkv": qkv,
            })

        qual_by_prompt = defaultdict(dict)
        for req in requests:
            qual_by_prompt[req["prompt"]][req["arm"]] = {
                "label": req["label"],
                "verified_audit_mode": req["verified"],
                "active_ffn_layers": req["active_ffn_layers"],
                "active_qkv_layers": req["active_qkv_layers"],
                "ffn_result_bytes": req["ffn"]["result_bytes"],
                "ffn_dma_write_bytes": req["ffn"]["dma_write_bytes"],
                "qkv_dma_write_bytes": req["qkv"]["dma_write_bytes"],
                "total_dma_write_bytes": req["total_dma_write_bytes"],
                "ffn_out_copy_ns": req["ffn"]["out_copy_ns"],
                "ffn_out_copy_ms": req["ffn"]["out_copy_ns"] / 1e6,
                "ffn_out_copy_rate_mb_s": req["ffn"]["out_copy_rate_mb_s"],
                "ffn_out_copy_rate_mib_s": req["ffn"]["out_copy_rate_mib_s"],
                "qkv_ioctl_minus_fabric_ns": req["qkv"]["ioctl_minus_fabric_ns"],
                "qkv_ioctl_minus_fabric_ms": req["qkv"]["ioctl_minus_fabric_ns"] / 1e6,
                "qkv_post_fabric_bound_mb_s": req["qkv"]["post_fabric_ioctl_bound_mb_s"],
                "qkv_post_fabric_bound_mib_s": req["qkv"]["post_fabric_ioctl_bound_mib_s"],
                "delivered_tok_per_s_with_audit_enabled": req["delivered_tok_per_s_with_audit_enabled"],
                "post_first_tok_per_s": req["post_first_tok_per_s"],
            }

        return {
            "available": True,
            "status": "qualification_rejected_raw_groups",
            "source_dir": portable_path(model_dir),
            "rejection_receipt": portable_path(rejection_path),
            "rejection_sha256": sha256_file(rejection_path),
            "rejection": rejection,
            "manifest_sha256": sha256_file(manifest_path),
            "runs_jsonl_sha256": sha256_bytes(raw),
            "runs_jsonl_count": len(records),
            "raw_stderr_files_verified": len(requests),
            "raw_group_file_sha256": raw_file_digests,
            "request_count": len(requests),
            "timed_rounds": 0,
            "timing_note": (
                "Gen3 aborted during qualification (PFL_VERIFY=1) on trial 5 due to 1 KHH1 decode "
                "certificate fallback (0 errors, 16/16 exact tokens). Kernel out_copy_ns and QKV "
                "ioctl_ns complete inside project() before userspace PFL_VERIFY shadow audit/trace I/O, "
                "so kernel DMA readback counters are unperturbed physical measurements, whereas "
                "prefill_s/elapsed_s include userspace audit_ns and must not be scored as timed tok/s."
            ),
            "qualification_raw_groups_by_prompt_and_arm": dict(sorted(qual_by_prompt.items())),
            "timed_medians_by_prompt_and_arm": {},
            "paired_round_throughput_and_bounds": {},
            "per_request": requests,
        }

    if "end" not in manifest:
        return {"available": False, "reason": f"Gen3 collector run incomplete (no 'end' in {manifest_path})"}

    require(len(records) == 42, f"expected 42 complete Gen3 receipts, got {len(records)}")

    requests = []
    raw_file_digests = {}

    for line_no, r in enumerate(records, 1):
        rnd = r["round"]
        prompt = r["prompt"]
        qkv_layers = r["qkv_layers"]
        converter = r["converter"]
        qualify = r["qualify"]
        arm = r["arm"]
        require(arm == f"q{qkv_layers}-{converter}", f"Gen3 arm mismatch: {arm}")
        label = f"{rnd}-{prompt}-q{qkv_layers}-{converter}" + ("-qualify" if qualify else "")

        err_path = model_dir / f"{label}.stderr"
        json_path = model_dir / f"{label}.json"
        require(err_path.is_file() and json_path.is_file(),
                f"Gen3 requires raw group files {err_path.name} and {json_path.name}")

        err_bytes = err_path.read_bytes()
        err_sha = sha256_bytes(err_bytes)
        out_sha = sha256_file(json_path)
        require(err_sha == r["stderr_sha256"] and out_sha == r["stdout_sha256"],
                f"Gen3 raw group digest mismatch on {label}")
        raw_file_digests[err_path.name] = err_sha
        raw_file_digests[json_path.name] = out_sha

        err_text = err_bytes.decode("utf-8")
        pfl_launches = parse_tag_lines(err_text, "PFL_LAUNCH")
        pfl_returns = parse_tag_lines(err_text, "PFL_RETURN")
        qkv_launches = parse_tag_lines(err_text, "QKV_LAUNCH")

        ffn = verify_and_summarize_ffn_tiles(prompt, "dma", pfl_launches, pfl_returns, layered=True)
        require(ffn["active_ffn_layers"] == 17, "Gen3 executes PFL_LAYERS=18 -> 17 active FFN layers")
        qkv = verify_and_summarize_qkv_tiles(prompt, qkv_layers, qkv_launches)

        # Cross-check against runs.jsonl counts summary
        require(ffn["tile_count"] == r["counts"]["PFL"]["tiles"] and
                ffn["cycles"] == r["counts"]["PFL"]["cycles"] and
                ffn["ioctl_ns"] == r["counts"]["PFL"]["ioctl_ns"],
                f"Gen3 FFN raw stderr totals disagree with runs.jsonl on {label}")
        require(qkv["tile_count"] == r["counts"]["QKV"]["tiles"] and
                qkv["cycles"] == r["counts"]["QKV"]["cycles"] and
                qkv["ioctl_ns"] == r["counts"]["QKV"]["ioctl_ns"],
                f"Gen3 QKV raw stderr totals disagree with runs.jsonl on {label}")

        elapsed_s = r["elapsed_s"]
        prefill_s = r["prefill_s"]
        ttft_s = r["ttft_s"]
        require(0 < prefill_s <= ttft_s < elapsed_s, "invalid Gen3 request time boundary")
        total_dma_bytes = ffn["dma_write_bytes"] + qkv["dma_write_bytes"]

        requests.append({
            "line": line_no,
            "label": label,
            "round": rnd,
            "prompt": prompt,
            "positions": PROMPTS[prompt],
            "arm": arm,
            "converter": converter,
            "verified": qualify,
            "quiet": (
                r["host_before"].get("quiet")
                if "quiet" in r["host_before"]
                else (
                    r["host_before"]["busy_cores_0_2"] <= 0.15
                    and max(r["host_before"]["busy_fraction"][c] for c in ("cpu0", "cpu1", "cpu2")) <= 0.15
                )
            ),
            "requested_layers": 18,
            "active_ffn_layers": 17,
            "active_qkv_layers": qkv_layers,
            "total_dma_write_bytes": total_dma_bytes,
            "prefill_s": prefill_s,
            "ttft_s": ttft_s,
            "elapsed_s": elapsed_s,
            "delivered_tok_per_s": 16.0 / elapsed_s,
            "post_first_tok_per_s": 15.0 / (elapsed_s - ttft_s),
            "out_copy_share_of_prefill": (ffn["out_copy_ns"] * 1e-9) / prefill_s,
            "out_copy_share_of_elapsed": (ffn["out_copy_ns"] * 1e-9) / elapsed_s,
            "ffn": ffn,
            "qkv": qkv,
        })

    by_prompt_arm = summarize_group_medians(requests)
    paired_rounds = summarize_paired_rounds(
        requests, ("q0-scalar", "q18-scalar", "q0-neon", "q18-neon"), cacheable_b_per_ns
    )
    holdout = {
        r["arm"]: {
            "active_ffn_layers": r["active_ffn_layers"],
            "active_qkv_layers": r["active_qkv_layers"],
            "ffn_out_copy_ns": r["ffn"]["out_copy_ns"],
            "ffn_out_copy_ms": r["ffn"]["out_copy_ns"] / 1e6,
            "ffn_dma_write_bytes": r["ffn"]["dma_write_bytes"],
            "qkv_dma_write_bytes": r["qkv"]["dma_write_bytes"],
            "total_dma_write_bytes": r["total_dma_write_bytes"],
            "ffn_out_copy_rate_mb_s": r["ffn"]["out_copy_rate_mb_s"],
            "qkv_ioctl_minus_fabric_ms": r["qkv"]["ioctl_minus_fabric_ns"] / 1e6,
            "qkv_post_fabric_bound_mb_s": r["qkv"]["post_fabric_ioctl_bound_mb_s"],
            "delivered_tok_per_s": r["delivered_tok_per_s"],
        }
        for r in requests
        if r["prompt"] == "holdout" and not r["verified"]
    }

    return {
        "available": True,
        "source_dir": portable_path(model_dir),
        "manifest_sha256": sha256_file(manifest_path),
        "runs_jsonl_sha256": sha256_bytes(raw),
        "raw_stderr_files_verified": len(records),
        "raw_group_file_sha256": raw_file_digests,
        "request_count": len(requests),
        "timed_medians_by_prompt_and_arm": by_prompt_arm,
        "holdout_unverified_by_arm": holdout,
        "paired_round_throughput_and_bounds": paired_rounds,
        "per_request": requests,
    }


def build_hypothesis_and_contract_section(gen1_report, gen2_report, gen3_report, cma_estimate_path=None):
    g1_med = gen1_report["timed_medians_by_prompt_and_arm"]
    short_dma = g1_med["short"]["dma"]
    storage_dma = g1_med["storage"]["dma"]
    short_mmio = g1_med["short"]["mmio"]
    storage_mmio = g1_med["storage"]["mmio"]

    # Tile-level L2-warm cacheable reference vs MT_NORMAL_NC steady-state from Gen1 timed storage requests
    storage_mmio_steady = [
        r["ffn"]["steady_tiles"]["rate_mb_s"]
        for r in gen1_report["per_request"]
        if r["round"] >= 1 and r["prompt"] == "storage" and r["arm"] == "mmio"
    ]
    storage_dma_steady = [
        r["ffn"]["steady_tiles"]["rate_mb_s"]
        for r in gen1_report["per_request"]
        if r["round"] >= 1 and r["prompt"] == "storage" and r["arm"] == "dma"
    ]
    storage_dma_first = [
        r["ffn"]["first_tile"]["out_copy_ns"]
        for r in gen1_report["per_request"]
        if r["round"] >= 1 and r["prompt"] == "storage" and r["arm"] == "dma"
    ]
    storage_dma_tile1_equiv = [
        (r["ffn"]["steady_tiles"]["out_copy_ns"] * 262144.0) / r["ffn"]["steady_tiles"]["bytes"]
        for r in gen1_report["per_request"]
        if r["round"] >= 1 and r["prompt"] == "storage" and r["arm"] == "dma"
    ]
    first_touch_fault_overhead_ns = median(
        f - s for f, s in zip(storage_dma_first, storage_dma_tile1_equiv)
    )

    # CPU write rate into MT_NORMAL_NC dma_mmap_coherent input buffer (stage_ns for 2,785,280 weight bytes)
    stage_rates_mb_s = [
        rate_mb_s(4096 * 680, r["ffn"]["stage_ns"])
        for r in gen1_report["per_request"]
        if r["round"] >= 1 and r["arm"] == "dma" and r["ffn"]["stage_ns"] > 0
    ]

    cma_probe_info = None
    if cma_estimate_path is not None and cma_estimate_path.is_file():
        cma_data = json.loads(cma_estimate_path.read_text())
        cma_probe_info = {
            "source_file": portable_path(cma_estimate_path),
            "sha256": sha256_file(cma_estimate_path),
            "cma_dmabuf_all16_copy_mb_s": cma_data["cma_dmabuf"]["all16"]["copy_GBps"] * 1000.0,
            "cma_dmabuf_all16_with_sync_mb_s": cma_data["cma_dmabuf"]["all16"]["with_sync_GBps"] * 1000.0,
            "ordinary_malloc_after_first_15_copy_mb_s": cma_data["ordinary"]["after_first_15"]["copy_GBps"] * 1000.0,
        }

    r12_evaluation = {
        "claim": "AGY R12 suggests coherent readback is limited near 125 MB/s and possibly costs ~128 ms across 18 layers.",
        "gen1_measured_storage_1_layer": {
            "bytes": storage_dma["ffn_dma_write_bytes"],
            "median_out_copy_ms": storage_dma["median_ffn_out_copy_ms"],
            "median_rate_mb_s_decimal": storage_dma["median_ffn_out_copy_rate_mb_s"],
            "median_rate_mib_s_binary": storage_dma["median_ffn_out_copy_rate_mib_s"],
            "steady_tiles_1_to_3_median_rate_mb_s_decimal": median(storage_dma_steady),
            "first_tile_user_bss_fault_overhead_ms": first_touch_fault_overhead_ns / 1e6,
            "naive_18x_extrapolation_ms": 18.0 * storage_dma["median_ffn_out_copy_ms"],
            "eligible_17x_extrapolation_with_single_bss_fault_ms": (
                storage_dma["median_ffn_out_copy_ms"]
                + 16.0 * (storage_dma["median_ffn_out_copy_ms"] - first_touch_fault_overhead_ns / 1e6)
            ),
        },
        "gen1_measured_short_1_layer": {
            "bytes": short_dma["ffn_dma_write_bytes"],
            "median_out_copy_ms": short_dma["median_ffn_out_copy_ms"],
            "median_rate_mb_s_decimal": short_dma["median_ffn_out_copy_rate_mb_s"],
            "median_rate_mib_s_binary": short_dma["median_ffn_out_copy_rate_mib_s"],
            "naive_18x_extrapolation_ms": 18.0 * short_dma["median_ffn_out_copy_ms"],
        },
        "prior_offline_roofline_discrepancy": {
            "prior_assumed_mt_normal_nc_read_mb_s": 600.0,
            "prior_assumed_18_layer_storage_ms": 27.525,
            "measured_slowdown_vs_prior_assumption": 600.0 / storage_dma["median_ffn_out_copy_rate_mb_s"],
        },
    }

    if gen2_report.get("available"):
        g2_med = gen2_report["timed_medians_by_prompt_and_layers"]
        r12_evaluation["gen2_measured_L18_actual_17_ffn_layers"] = {
            "storage_bytes": g2_med["storage"]["L18"]["ffn_dma_write_bytes"],
            "storage_median_out_copy_ms": g2_med["storage"]["L18"]["median_ffn_out_copy_ms"],
            "storage_median_rate_mb_s": g2_med["storage"]["L18"]["median_ffn_out_copy_rate_mb_s"],
            "short_bytes": g2_med["short"]["L18"]["ffn_dma_write_bytes"],
            "short_median_out_copy_ms": g2_med["short"]["L18"]["median_ffn_out_copy_ms"],
            "short_median_rate_mb_s": g2_med["short"]["L18"]["median_ffn_out_copy_rate_mb_s"],
        }

    if gen3_report.get("available"):
        g3_med = gen3_report.get("timed_medians_by_prompt_and_arm", {})
        if "storage" in g3_med:
            r12_evaluation["gen3_measured_17_ffn_plus_18_qkv_layers"] = {
                arm: {
                    "storage_ffn_bytes": g3_med["storage"][arm]["ffn_dma_write_bytes"],
                    "storage_qkv_bytes": g3_med["storage"][arm]["qkv_dma_write_bytes"],
                    "storage_total_dma_bytes": g3_med["storage"][arm]["total_dma_write_bytes"],
                    "storage_median_ffn_out_copy_ms": g3_med["storage"][arm]["median_ffn_out_copy_ms"],
                    "storage_median_ffn_rate_mb_s": g3_med["storage"][arm]["median_ffn_out_copy_rate_mb_s"],
                    "storage_median_qkv_ioctl_minus_fabric_ms": (
                        g3_med["storage"][arm]["median_qkv_ioctl_minus_fabric_ns"] / 1e6
                    ),
                    "short_total_dma_bytes": g3_med["short"][arm]["total_dma_write_bytes"],
                    "short_median_ffn_out_copy_ms": g3_med["short"][arm]["median_ffn_out_copy_ms"],
                    "short_median_qkv_ioctl_minus_fabric_ms": (
                        g3_med["short"][arm]["median_qkv_ioctl_minus_fabric_ns"] / 1e6
                    ),
                }
                for arm in sorted(g3_med["storage"])
            }
        elif "qualification_raw_groups_by_prompt_and_arm" in gen3_report:
            r12_evaluation["gen3_qualification_raw_groups_17_ffn_plus_18_qkv_layers"] = (
                gen3_report["qualification_raw_groups_by_prompt_and_arm"]
            )

    llc_cma_distinction = {
        "measured_rates_on_kv260_mb_s_decimal": {
            "dma_d_out_mt_normal_nc_cpu_read_short_median": short_dma["median_ffn_out_copy_rate_mb_s"],
            "dma_d_out_mt_normal_nc_cpu_read_storage_median": storage_dma["median_ffn_out_copy_rate_mb_s"],
            "dma_d_out_mt_normal_nc_cpu_read_steady_tiles_median": median(storage_dma_steady),
            "dma_ctx_buffer_mt_normal_nc_cpu_write_stage_median": median(stage_rates_mb_s),
            "mmio_kvmalloc_mt_normal_cpu_read_short_median": short_mmio["median_ffn_out_copy_rate_mb_s"],
            "mmio_kvmalloc_mt_normal_cpu_read_storage_median": storage_mmio["median_ffn_out_copy_rate_mb_s"],
            "mmio_kvmalloc_mt_normal_l2_warm_steady_tiles_median": median(storage_mmio_steady),
            "cma_dmabuf_cacheable_userspace_probe": cma_probe_info,
        },
        "hypotheses": {
            "cma_physical_dram_bottleneck": {
                "status": "refuted_by_measured_rates",
                "evidence": (
                    "CMA physical low-DDR pages (< 2 GiB) sustain ~1.04 GB/s CPU write-combining stores "
                    "(stage_ns into dma_mmap_coherent), ~1.58 GB/s single-port PL AXI HP2 reads (11.996 GB/s "
                    "on 4-port KHH2), and 2.162 GB/s userspace memcpy+DMA_BUF_IOCTL_SYNC when mapped cacheable "
                    "(MT_NORMAL) via /dev/dma_heap/reserved. CMA physical placement does not cap readback at ~125 MB/s."
                ),
            },
            "arm64_mt_normal_nc_noncacheable_cpu_read_stall": {
                "status": "confirmed_by_source_and_measured_rates",
                "evidence": (
                    "pfl1_probe requires a non-coherent DT node on non-snooping S_AXI_HP2_FPD and allocates "
                    "d->out (262,144 B) with dma_alloc_coherent, which ARM64 Linux maps as MT_NORMAL_NC "
                    "(pgprot_dmacoherent). In-order Cortex-A53 @ 1.333 GHz coalesces stores via its write-merge "
                    "buffer (~1.04 GB/s) but cannot cache-fill or hardware-prefetch MT_NORMAL_NC loads during "
                    "copy_to_user, stalling ~110-125 ns per 16-byte load (~128-146 MB/s steady-state)."
                ),
            },
            "zynqmp_llc_or_hardware_coherent_port_hypothesis": {
                "status": "architectural_distinction_and_speculative_unmeasured_on_pfl1",
                "evidence": (
                    "Zynq UltraScale+ MPSoC (XCZU5EV) has no system-level DDR LLC outside the 1 MiB shared "
                    "Cortex-A53 L2 cache behind CCI-400. S_AXI_HP2_FPD bypasses CCI-400 directly to DDRC. "
                    "Routing writes through S_AXI_HPC0/1_FPD (CCI-400 snoop-invalidate, not L2 allocation) "
                    "or S_AXI_ACP_FPD (1 MiB L2 shared with 3 active worker threads) requires a new Vivado "
                    "BD/bitstream/DTBO. Software streaming DMA on existing HP2 (cacheable MT_NORMAL CMA + "
                    "dma_sync_single_for_cpu / DC CIVAC invalidation) avoids MT_NORMAL_NC stalls without RTL "
                    "changes, but its net gain is bounded by the ceteris-paribus speculative ceilings in each "
                    "cohort report and remains unmeasured on pfl1. Resident full-decoder PL execution (op16/op17) "
                    "keeps inter-layer tensors in DDR without per-layer copy_to_user readback."
                ),
            },
        },
    }

    return {
        "agy_r12_evaluation": r12_evaluation,
        "llc_and_cma_hypothesis_analysis": llc_cma_distinction,
    }


def counter_semantics_contract():
    return {
        "out_copy_ns": {
            "logged_field": "PFL_RETURN.out_copy_ns",
            "kernel_field": "struct pfl1_transfer.result_copy_ns",
            "source_location": "sw/driver/pfl1_command.inc:141-158",
            "clock": "ktime_get_ns() (CLOCK_MONOTONIC)",
            "exact_scope": (
                "Wall nanoseconds spent inside pfl1_submit() executing copy_to_user() from kernel "
                "d->out (DMA mode, dma_alloc_coherent MT_NORMAL_NC) or kvmalloc result[] (MMIO mode, "
                "MT_NORMAL) into userspace pfl_out[4096*8]. Includes first-touch user BSS page faults "
                "on pfl_out during the first tile of each fresh process (~0.257 ms for 64 x 4 KiB pages)."
            ),
            "excluded_intervals": [
                "device_ns (PFL_LAUNCH.device_ns <- s->command_ns: START writel to DONE/FAULT status poll, includes PL DMA writes)",
                "return_ns (PFL_LAUNCH.return_ns <- s->readback_ns: CSR counter reads + dma_rmb() in DMA mode, or 2*outputs 32-bit MMIO readl loop in MMIO mode)",
                "kernel_other_ns (kernel_ns - device_ns - return_ns - out_copy_ns: copy_from_user of pfl1_transfer, request validation, MMIO setup writels, trailing copy_to_user of pfl1_transfer)",
                "convert_ns (userspace Q40 int64 -> IEEE-754 binary32 scalar ldexpf or NEON conversion)",
                "publish_ns (userspace memcpy from role cache into GGML destination tensor strides)",
            ],
            "gen3_qkv_note": (
                "Gen3 QKV calls the identical pfl_submit_mode() / PFL1_TRANSFER ioctl and reads back "
                "12,288*batch bytes from the same d->out buffer inside ioctl_ns, but qkv_cpu.inc logs "
                "only QKV_LAUNCH (write_bytes, b_responses, cycles, stage_ns, ioctl_ns, quant_ns, convert_ns) "
                "and omits a separate QKV_RETURN line. Therefore QKV out_copy_ns is not directly metered; "
                "ioctl_ns - (cycles * 8 ns) is reported separately as a strict post-fabric upper bound."
            ),
        },
        "byte_count_sources": {
            "PFL_LAUNCH.result_bytes": (
                "Kernel byte count idx * sizeof(s64) = row_count * token_count * 8 passed to copy_to_user "
                "(sw/driver/pfl1_command.inc:107). Equals 32,768 * batch for 4,096-row FFN gate+up."
            ),
            "PFL_RETURN.write_bytes_and_QKV_LAUNCH.write_bytes": (
                "Hardware PL AXI DMA byte counter read via readl(d->regs + WRITE_BYTES) at CSR offset 0x44 "
                "(sw/driver/pfl1_command.inc:74), validated by pfl_dma_valid() == 8 * rows * batch "
                "(32,768 * batch for FFN, 12,288 * batch for 1,536-row QKV; 0 in MMIO mode)."
            ),
            "PFL_RETURN.pio_words": (
                "Kernel 32-bit MMIO read count idx * 2 from CSR RESULTS window 0x40000 in MMIO mode "
                "(8,192 * batch 32-bit words = 32,768 * batch bytes; 0 in DMA mode)."
            ),
            "eligible_layer_geometry": (
                "Gemma 3 270M has 18 transformer blocks (0..17). In the frozen 16-token generation graph, "
                "block 17 slices to 1 token (n=1 < 2) before FFN, so PFL_LAYERS=18 executes 17 FFN prefill "
                "layers (0..16), whereas PFL_QKV_LAYERS=18 executes all 18 QKV prefill layers (0..17)."
            ),
        },
    }


def production_op6_reservation():
    return {
        "opcode": 6,
        "symbolic_names": {
            "compile_program_py": "linear (designs/gemma_decoder/compile_program.py:15)",
            "gemma_pfl_endpoint_v": "LEGACY_LINEAR = 6 (designs/gemma_decoder/rtl/gemma_pfl_endpoint.v:26)",
            "gemma_decoder_kv260_sv": "selected_projection = cmd_op==6 || cmd_op==16 || cmd_op==17 (designs/gemma_decoder/rtl/gemma_decoder_kv260.sv:59)",
        },
        "current_production_contract": {
            "signature_csr_0x0000": "0x47444501",
            "profile_id_csr_0x0068": "0x01080007",
            "op_mask_csr_0x0074": "0x00035ffe",
            "op6_bit_in_op_mask": "0x00000040 (bit 6 set; companion op7 from_q40 is 0x00000080, bit 7 set)",
            "retired_op6_commands_in_profile_0x01080007": 0,
            "active_replacement_in_profile_0x01080007": "op16 (native_linear / EXACT_LINEAR) and op17 (native_ffn / EXACT_FFN)",
        },
        "removal_gate_policy": (
            "RESERVED — NO PRODUCTION CHANGES IN THIS WORKTREE. op6 (LEGACY_LINEAR signed-Q40 DMA projection) "
            "may ONLY be removed from production gemma_decoder_kv260 / gemma_pfl_endpoint / kv260_live_prefill "
            "together with: (1) an explicit OP_MASK (CSR 0x0074 BUILT_OPS, e.g. clearing bit 6 -> 0x00035fbe "
            "or bits 6..7 -> 0x00035f3e) and signature/profile version update synchronized across RTL, "
            "prepare_system.py, fpga/kv260/freeze.py, gemma_decoder_kv260_tb.sv, and resident mmio_replay.cpp; "
            "and (2) a standalone regression verifying both exact-profile decode closure and clean fail-closed "
            "unsupported-opcode fault retirement when op6 is issued, while preserving standalone non-resident "
            "PFL1 Q40 testbenches/consumers."
        ),
        "production_files_modified": [],
    }


def run_analysis(gen1_path, gen1_raw_dir=None, gen2_path=None, gen3_path=None, cma_estimate_path=None):
    gen1_report, cacheable_b_per_ns = analyze_gen1(gen1_path, raw_dir=gen1_raw_dir)
    gen2_report = (
        analyze_gen2(gen2_path, cacheable_b_per_ns)
        if gen2_path is not None
        else {"available": False, "reason": "not specified"}
    )
    gen3_report = (
        analyze_gen3(gen3_path, cacheable_b_per_ns)
        if gen3_path is not None
        else {"available": False, "reason": "not specified"}
    )
    synthesis = build_hypothesis_and_contract_section(
        gen1_report, gen2_report, gen3_report, cma_estimate_path=cma_estimate_path
    )
    return {
        "schema": "kv260-dma-output-readback-v1",
        "scope": (
            "Independent deterministic offline measurement of PFL1 DMA output readback (out_copy_ns, "
            "byte counts with kernel/CSR sources, medians by prompt and active layers, LLC/CMA vs "
            "MT_NORMAL_NC distinction, speculative ceteris-paribus ceilings, and actual delivered throughput). "
            "No board, Vivado, benchmark, or RTL modifications."
        ),
        "counter_semantics": counter_semantics_contract(),
        **synthesis,
        "production_reservations": {
            "op6_legacy_linear": production_op6_reservation(),
        },
        "cohorts": {
            "gen1": gen1_report,
            "gen2": gen2_report,
            "gen3": gen3_report,
        },
    }


def main():
    here = Path(__file__).resolve().parent
    default_gen1 = here.parent / "gen1" / "model" / "runs.jsonl"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gen1", type=Path, default=default_gen1, help="Path to Gen1 model/runs.jsonl")
    parser.add_argument("--gen1-raw-dir", type=Path, default=None, help="Optional Gen1 raw *.stderr dir")
    parser.add_argument("--gen2", type=Path, default=None, help="Optional Gen2 board directory or model/ dir")
    parser.add_argument("--gen3", type=Path, default=None, help="Optional Gen3 board directory or model/ dir")
    parser.add_argument("--cma-estimate", type=Path, default=None, help="Optional board/resident/estimate.json")
    parser.add_argument("--output", type=Path, default=None, help="Write JSON output to file instead of stdout")
    parser.add_argument("--compact-per-request", action="store_true",
                        help="Omit verbose per_request arrays? Default keeps full per_request totals.")
    args = parser.parse_args()

    try:
        report = run_analysis(
            gen1_path=args.gen1,
            gen1_raw_dir=args.gen1_raw_dir,
            gen2_path=args.gen2,
            gen3_path=args.gen3,
            cma_estimate_path=args.cma_estimate,
        )
        if args.compact_per_request:
            for cohort in report["cohorts"].values():
                cohort.pop("per_request", None)
        rendered = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if args.output is not None:
            args.output.write_text(rendered)
        else:
            sys.stdout.write(rendered)
    except (KeyError, OSError, TypeError, ValueError, ArithmeticError) as exc:
        parser.exit(1, f"DMA readback measurement failed: {exc}\n")


if __name__ == "__main__":
    main()
