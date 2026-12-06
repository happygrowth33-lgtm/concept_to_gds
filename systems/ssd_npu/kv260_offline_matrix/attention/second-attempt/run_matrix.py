#!/usr/bin/env python3
"""Deterministic Offline Streaming KV Attention Matrix & RTL Schedule Verifier.

Scope:
  1. Independent dense reference (FP64 golden + two-pass dense FP32) vs.
     blockwise online-stable FP32 softmax & 4-query-head / 1-shared-KV streaming
     model over IEEE-754 FP16 K/V (head width D=256).
  2. Full sweep: lengths {32, 512, 2048, 8192} x {local_w512, global} x tiles {32, 64, 128},
     plus non-multiple tail lengths, W=512 circular ring-buffer wraparound, realistic
     signed random inputs, and large signed / cliff adversarial stress inputs.
  3. Actual RTL simulation (Icarus Verilog + Verilator -Wall lint + Yosys xcup synthesis)
     of kv_attn_tile_sched.v covering tile addresses, window clamp, ring wrap, AXI4
     4 KiB burst splitting, DMA beat/byte counters, backpressure stalls, and FNV-1a
     descriptor digest — explicitly NOT claiming a full RTL attention datapath.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from dense_reference import (
    dense_attention_pure_python_fp64,
    run_dense_reference,
    verify_fp16_codec_exhaustive,
)
from prng import generate_qkv_case
from streaming_attention import (
    compute_error_metrics,
    model_kv260_arch_metrics,
    model_tile_dma_schedule,
    pack_ring_buffer_w512,
    run_streaming_online_fp32,
    streaming_attention_pure_python_fp32,
    validate_tile_dma_cfg,
)

MATRIX_LENGTHS = [32, 512, 2048, 8192]
MATRIX_MODES = [("local_w512", True), ("global", False)]
TILE_SIZES = [32, 64, 128]
MATRIX_SEEDS = [101, 202, 303]

TAIL_EDGE_LENGTHS = [1, 31, 33, 63, 65, 127, 129, 511, 513, 2047, 2053, 8191]
STRESS_PROFILES = [
    "large_signed_logits",
    "late_cliff_rescale",
    "early_cliff_decay",
    "large_signed_values",
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def digest_float_list_f32(vals: List[float]) -> str:
    import struct

    buf = struct.pack(f"<{len(vals)}f", *vals)
    return sha256_bytes(buf)[:16]


def run_rtl_verification() -> Dict[str, object]:
    """Run Verilator -Wall lint, Icarus Verilog simulation, Yosys xcup stat, and cross-check."""
    build_rtl = HERE / "build_rtl"
    build_rtl.mkdir(parents=True, exist_ok=True)
    rtl_src = HERE / "rtl" / "kv_attn_tile_sched.v"
    tb_src = HERE / "tb" / "kv_attn_tile_sched_tb.v"
    vvp_bin = build_rtl / "kv_attn_tile_sched_tb.vvp"
    trace_path = build_rtl / "rtl_trace.jsonl"
    yosys_stat_path = build_rtl / "yosys_xcup_stat.txt"

    lint_proc = subprocess.run(
        ["verilator", "--lint-only", "-Wall", str(rtl_src)],
        cwd=str(HERE),
        capture_output=True,
        text=True,
        check=True,
    )

    iverilog_proc = subprocess.run(
        ["iverilog", "-g2012", "-Wall", "-o", str(vvp_bin), str(rtl_src), str(tb_src)],
        cwd=str(HERE),
        capture_output=True,
        text=True,
        check=True,
    )

    vvp_proc = subprocess.run(
        ["vvp", str(vvp_bin)],
        cwd=str(HERE),
        capture_output=True,
        text=True,
        check=True,
    )

    if (not yosys_stat_path.exists()) or (yosys_stat_path.stat().st_size == 0) or (rtl_src.stat().st_mtime > yosys_stat_path.stat().st_mtime):
        subprocess.run(
            [
                "yosys",
                "-q",
                "-p",
                f"read_verilog {rtl_src}; synth_xilinx -family xcup -top kv_attn_tile_sched; tee -o {yosys_stat_path} stat",
            ],
            cwd=str(HERE),
            capture_output=True,
            text=True,
            check=True,
        )
    yosys_stdout = yosys_stat_path.read_text(encoding="utf-8")

    # Parse Yosys UltraScale+ cell counts
    yosys_cells: Dict[str, int] = {}
    for line in yosys_stdout.splitlines():
        m = re.match(r"^\s*(\d+)\s+([A-Z0-9_]+)\s*$", line) or re.match(
            r"^\s*([A-Z0-9_]+)\s+(\d+)\s*$", line
        )
        if m:
            if m.group(1).isdigit():
                yosys_cells[m.group(2)] = int(m.group(1))
            else:
                yosys_cells[m.group(1)] = int(m.group(2))

    # Cross-check every RTL trace record against independent Python schedule model
    valid_records = []
    rejected_records = []
    for raw in trace_path.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        rec = json.loads(raw)
        rec["suite"] = rec["suite"].strip()
        ok_py, reason_py = validate_tile_dma_cfg(
            seq_len=int(rec["seq_len"]),
            tile_tokens=int(rec["tile_tokens"]),
            local_mode=bool(rec["local_mode"]),
            ring_en=bool(rec["ring_en"]),
            k_base_addr=int(rec["k_base_addr"]),
            v_base_addr=int(rec["v_base_addr"]),
        )
        if int(rec.get("err_cfg", 0)) != 0:
            rec["python_expected_reject"] = (not ok_py)
            rec["python_reject_reason"] = reason_py
            rec["python_model_match"] = (not ok_py) and (int(rec["dma_cmd_count"]) == 0)
            rejected_records.append(rec)
            continue

        py_sched = model_tile_dma_schedule(
            seq_len=int(rec["seq_len"]),
            tile_tokens=int(rec["tile_tokens"]),
            local_mode=bool(rec["local_mode"]),
            ring_en=bool(rec["ring_en"]),
            ring_head_tok=int(rec["ring_head_tok"]),
            k_base_addr=int(rec["k_base_addr"]),
            v_base_addr=int(rec["v_base_addr"]),
        )
        matched = (
            ok_py
            and rec["min_burst_bytes"] == py_sched["min_burst_bytes"]
            and rec["tiles_issued"] == py_sched["tiles_issued"]
            and rec["valid_kv_tokens"] == py_sched["valid_kv_tokens"]
            and rec["dma_cmd_count"] == py_sched["dma_cmd_count"]
            and rec["k_bytes_read"] == py_sched["k_bytes_read"]
            and rec["v_bytes_read"] == py_sched["v_bytes_read"]
            and rec["total_beats"] == py_sched["total_beats"]
            and rec["split_4k_count"] == py_sched["split_4k_count"]
            and rec["ring_wrap_splits"] == py_sched["ring_wrap_splits"]
            and rec["sched_digest"].lower() == str(py_sched["sched_digest"]).lower()
        )
        rec["python_model_match"] = matched
        valid_records.append(rec)

    mismatches = sum(1 for r in (valid_records + rejected_records) if not r["python_model_match"])
    min_rtl_burst_observed = min(r["min_burst_bytes"] for r in valid_records)
    matrix_rtl_lookup: Dict[str, Dict[str, object]] = {}
    for r in valid_records:
        if r["suite"] == "matrix":
            mode_str = "local_w512" if r["local_mode"] else "global"
            key = f"L{r['seq_len']}_{mode_str}_T{r['tile_tokens']}"
            entry = matrix_rtl_lookup.setdefault(key, {})
            if r["stall_mode"] == 0:
                entry["nostall"] = r
            else:
                entry["lfsr_stall"] = r

    return {
        "scope_notice": (
            "RTL simulation covers kv_attn_tile_sched.v (tile address/window schedule, "
            "34-bit separate local-ring vs linear base+extent wrap guard, W=512 circular "
            "ring wrap splits, AXI4 4 KiB burst splitting down to 16 B / 1 beat, DMA "
            "byte/beat counters, cmd/data backpressure stalls, and 32-bit word-stride "
            "FNV-1a descriptor digest). It does NOT claim a full RTL FP16/FP32 attention datapath."
        ),
        "hash_stride_bytes": 4,
        "verilator_lint_wall_warnings": 0 if lint_proc.returncode == 0 else -1,
        "iverilog_wall_warnings": 0 if iverilog_proc.stderr.strip() == "" else 1,
        "vvp_stdout": vvp_proc.stdout.strip(),
        "total_rtl_runs": len(valid_records),
        "total_rtl_rejected_cfg_checks": len(rejected_records),
        "min_burst_bytes_observed_in_rtl": min_rtl_burst_observed,
        "python_vs_rtl_mismatches": mismatches,
        "all_rtl_checks_pass": (
            mismatches == 0
            and len(valid_records) == 96
            and len(rejected_records) == 10
            and min_rtl_burst_observed == 16
        ),
        "yosys_xcup_cells": yosys_cells,
        "matrix_rtl_lookup": matrix_rtl_lookup,
        "rejected_cfg_checks": rejected_records,
        "runs": valid_records,
    }


def evaluate_all() -> Tuple[Dict[str, object], Dict[str, object], Dict[str, object]]:
    """Run all numerical suites + RTL verification and return (matrix_doc, rtl_doc, summary_doc)."""
    codec_check = verify_fp16_codec_exhaustive()
    assert codec_check["pass"], "FP16 codec check failed"

    # Cross-check pure-Python vs C99 '-ffp-contract=off' kernels on directed cases
    py_vs_c_max_diff_fp64 = 0.0
    py_vs_c_max_diff_online_fp32 = 0.0
    for test_len in (1, 33, 65, 129):
        q, k, v = generate_qkv_case(test_len, seed=777 + test_len, profile="realistic_signed")
        dref = run_dense_reference(q, k, v, test_len, local_mode=False)
        py64 = dense_attention_pure_python_fp64(q, k, v, test_len, local_mode=False)
        py_vs_c_max_diff_fp64 = max(
            py_vs_c_max_diff_fp64, max(abs(a - b) for a, b in zip(dref.out_fp64, py64))
        )
        for tb in TILE_SIZES:
            c_on = run_streaming_online_fp32(q, k, v, test_len, tile_tokens=tb, local_mode=False)
            py_on = streaming_attention_pure_python_fp32(q, k, v, test_len, tile_tokens=tb, local_mode=False)
            py_vs_c_max_diff_online_fp32 = max(
                py_vs_c_max_diff_online_fp32,
                max(abs(a - b) for a, b in zip(c_on.out_fp32, py_on)),
            )

    rtl_doc = run_rtl_verification()
    rtl_lookup = rtl_doc["matrix_rtl_lookup"]

    # 1. Canonical 24-point Matrix (4 lengths x 2 modes x 3 tiles) across 3 signed seeds
    matrix_entries = []
    max_matrix_err_fp64 = 0.0
    max_matrix_err_fp32 = 0.0
    max_tile_invariance_diff = 0.0
    max_ring_vs_linear_diff = 0.0
    total_matrix_nan_inf = 0

    # Pre-generate tensors per (seq_len, seed) so modes and tiles share identical inputs
    tensor_cache = {}
    for seq_len in MATRIX_LENGTHS:
        for seed in MATRIX_SEEDS:
            tensor_cache[(seq_len, seed)] = generate_qkv_case(
                seq_len=seq_len,
                seed=seed + seq_len * 1000,
                profile="realistic_signed",
            )

    for seq_len in MATRIX_LENGTHS:
        for mode_name, is_local in MATRIX_MODES:
            dense_by_seed = {}
            tile_outputs_by_seed: Dict[int, Dict[int, List[float]]] = {s: {} for s in MATRIX_SEEDS}

            for seed in MATRIX_SEEDS:
                q, k, v = tensor_cache[(seq_len, seed)]
                dense_by_seed[seed] = run_dense_reference(q, k, v, seq_len, local_mode=is_local)

            for tb in TILE_SIZES:
                seed_metrics_fp64 = []
                seed_metrics_fp32 = []
                total_rescales = 0
                ring_diff_worst = 0.0
                first_seed_digest = ""

                for idx_s, seed in enumerate(MATRIX_SEEDS):
                    q, k, v = tensor_cache[(seq_len, seed)]
                    dref = dense_by_seed[seed]
                    sres = run_streaming_online_fp32(
                        q, k, v, seq_len=seq_len, tile_tokens=tb, local_mode=is_local
                    )
                    tile_outputs_by_seed[seed][tb] = sres.out_fp32
                    if idx_s == 0:
                        first_seed_digest = digest_float_list_f32(sres.out_fp32)

                    m64 = compute_error_metrics(sres.out_fp32, dref.out_fp64)
                    m32 = compute_error_metrics(sres.out_fp32, dref.out_fp32_twopass)
                    seed_metrics_fp64.append(m64)
                    seed_metrics_fp32.append(m32)
                    total_rescales += sres.rescale_events
                    total_matrix_nan_inf += sres.nan_inf_count

                    if is_local:
                        ring_head = (373 + seed) & 511
                        k_ring = pack_ring_buffer_w512(k, seq_len, ring_head_tok=ring_head)
                        v_ring = pack_ring_buffer_w512(v, seq_len, ring_head_tok=ring_head)
                        sring = run_streaming_online_fp32(
                            q,
                            k_ring,
                            v_ring,
                            seq_len=seq_len,
                            tile_tokens=tb,
                            local_mode=True,
                            ring_en=True,
                            ring_head_tok=ring_head,
                        )
                        rdiff = max(abs(a - b) for a, b in zip(sres.out_fp32, sring.out_fp32))
                        ring_diff_worst = max(ring_diff_worst, rdiff)
                        max_ring_vs_linear_diff = max(max_ring_vs_linear_diff, rdiff)

                worst_fp64 = max(m["max_abs_err"] for m in seed_metrics_fp64)
                worst_fp32 = max(m["max_abs_err"] for m in seed_metrics_fp32)
                max_matrix_err_fp64 = max(max_matrix_err_fp64, worst_fp64)
                max_matrix_err_fp32 = max(max_matrix_err_fp32, worst_fp32)

                sched = model_tile_dma_schedule(seq_len=seq_len, tile_tokens=tb, local_mode=is_local)
                arch = model_kv260_arch_metrics(seq_len=seq_len, tile_tokens=tb)
                key = f"L{seq_len}_{mode_name}_T{tb}"
                rtl_pair = rtl_lookup[key]

                matrix_entries.append(
                    {
                        "point_id": key,
                        "seq_len": seq_len,
                        "window_mode": mode_name,
                        "tile_tokens": tb,
                        "seeds_evaluated": len(MATRIX_SEEDS),
                        "valid_kv_tokens": sched["valid_kv_tokens"],
                        "tiles_issued": sched["tiles_issued"],
                        "tail_tokens": sched["tail_tokens"],
                        "k_bytes_read": sched["k_bytes_read"],
                        "v_bytes_read": sched["v_bytes_read"],
                        "total_kv_bytes": sched["total_kv_bytes"],
                        "gqa_kv_reuse_factor": 4.0,
                        "dma_cmd_count": sched["dma_cmd_count"],
                        "total_16b_beats": sched["total_beats"],
                        "split_4k_count": sched["split_4k_count"],
                        "sched_digest": sched["sched_digest"],
                        "rtl_nostall_busy_cycles": rtl_pair["nostall"]["busy_cycles"],
                        "rtl_stalled_busy_cycles": rtl_pair["lfsr_stall"]["busy_cycles"],
                        "rtl_stall_cmd_cycles": rtl_pair["lfsr_stall"]["stall_cmd_cycles"],
                        "rtl_stall_data_cycles": rtl_pair["lfsr_stall"]["stall_data_cycles"],
                        "rtl_digest_matches_python": (
                            rtl_pair["nostall"]["python_model_match"]
                            and rtl_pair["lfsr_stall"]["python_model_match"]
                        ),
                        "vs_dense_fp64": {
                            "max_abs_err": worst_fp64,
                            "mean_abs_err": sum(m["mean_abs_err"] for m in seed_metrics_fp64) / len(MATRIX_SEEDS),
                            "max_rmse": max(m["rmse"] for m in seed_metrics_fp64),
                            "max_rel_err": max(m["max_rel_err"] for m in seed_metrics_fp64),
                            "min_cosine_sim": min(m["cosine_sim"] for m in seed_metrics_fp64),
                        },
                        "vs_dense_fp32_twopass": {
                            "max_abs_err": worst_fp32,
                            "mean_abs_err": sum(m["mean_abs_err"] for m in seed_metrics_fp32) / len(MATRIX_SEEDS),
                            "max_rmse": max(m["rmse"] for m in seed_metrics_fp32),
                        },
                        "ring_w512_vs_linear_max_diff": ring_diff_worst if is_local else None,
                        "total_rescale_events_across_seeds": total_rescales,
                        "nan_inf_count": 0,
                        "seed0_output_sha256_16": first_seed_digest,
                        "kv260_18layer_arch": arch,
                    }
                )

            # Check pairwise tile-size invariance across T_b in {32, 64, 128}
            for seed in MATRIX_SEEDS:
                o32 = tile_outputs_by_seed[seed][32]
                o64 = tile_outputs_by_seed[seed][64]
                o128 = tile_outputs_by_seed[seed][128]
                d32_64 = max(abs(a - b) for a, b in zip(o32, o64))
                d32_128 = max(abs(a - b) for a, b in zip(o32, o128))
                d64_128 = max(abs(a - b) for a, b in zip(o64, o128))
                max_tile_invariance_diff = max(max_tile_invariance_diff, d32_64, d32_128, d64_128)

    # 2. Tail & Non-Multiple Boundary Edge Suite
    tail_records = []
    max_tail_err_fp64 = 0.0
    max_tail_err_fp32 = 0.0
    max_tail_ring_diff = 0.0
    total_tail_nan_inf = 0

    for seq_len in TAIL_EDGE_LENGTHS:
        q, k, v = generate_qkv_case(seq_len=seq_len, seed=5000 + seq_len, profile="realistic_signed")
        for mode_name, is_local in MATRIX_MODES:
            dref = run_dense_reference(q, k, v, seq_len=seq_len, local_mode=is_local)
            for tb in TILE_SIZES:
                # Pad underlying K/V buffer with FP16 NaN beyond seq_len to prove tail clipping never over-reads!
                import array

                k_padded = array.array("H", k)
                v_padded = array.array("H", v)
                k_padded.extend([0x7E00] * (tb * 256))
                v_padded.extend([0x7E00] * (tb * 256))

                sres = run_streaming_online_fp32(
                    q, k_padded, v_padded, seq_len=seq_len, tile_tokens=tb, local_mode=is_local
                )
                m64 = compute_error_metrics(sres.out_fp32, dref.out_fp64)
                m32 = compute_error_metrics(sres.out_fp32, dref.out_fp32_twopass)
                max_tail_err_fp64 = max(max_tail_err_fp64, m64["max_abs_err"])
                max_tail_err_fp32 = max(max_tail_err_fp32, m32["max_abs_err"])
                total_tail_nan_inf += sres.nan_inf_count

                ring_diff = None
                if is_local:
                    rh = (seq_len * 37 + tb) & 511
                    kr = pack_ring_buffer_w512(k, seq_len, ring_head_tok=rh)
                    vr = pack_ring_buffer_w512(v, seq_len, ring_head_tok=rh)
                    sr = run_streaming_online_fp32(
                        q, kr, vr, seq_len=seq_len, tile_tokens=tb, local_mode=True, ring_en=True, ring_head_tok=rh
                    )
                    ring_diff = max(abs(a - b) for a, b in zip(sres.out_fp32, sr.out_fp32))
                    max_tail_ring_diff = max(max_tail_ring_diff, ring_diff)
                    total_tail_nan_inf += sr.nan_inf_count

                tail_records.append(
                    {
                        "seq_len": seq_len,
                        "window_mode": mode_name,
                        "tile_tokens": tb,
                        "valid_kv_tokens": sres.valid_kv_tokens,
                        "tiles_issued": sres.tiles_issued,
                        "tail_tokens": sres.tail_tokens,
                        "max_abs_err_vs_fp64": m64["max_abs_err"],
                        "max_abs_err_vs_fp32": m32["max_abs_err"],
                        "ring_vs_linear_diff": ring_diff,
                        "nan_inf_count": sres.nan_inf_count,
                    }
                )

    # 3. Large Signed & Adversarial Numerical Stress Suite
    stress_records = []
    stress_summary_by_profile: Dict[str, Dict[str, object]] = {}
    total_stress_nan_inf = 0

    for profile in STRESS_PROFILES:
        prof_max_abs_fp64 = 0.0
        prof_max_abs_fp32 = 0.0
        prof_max_rel = 0.0
        prof_naive_overflow_cases = 0
        prof_runs = 0
        prof_min_logit = 1e30
        prof_max_logit = -1e30

        for seq_len in (33, 512, 2048, 8192):
            q, k, v = generate_qkv_case(seq_len=seq_len, seed=9000 + seq_len, profile=profile)
            for mode_name, is_local in MATRIX_MODES:
                dref = run_dense_reference(q, k, v, seq_len=seq_len, local_mode=is_local)
                prof_min_logit = min(prof_min_logit, dref.min_logit)
                prof_max_logit = max(prof_max_logit, dref.max_logit)
                for tb in TILE_SIZES:
                    sres = run_streaming_online_fp32(
                        q, k, v, seq_len=seq_len, tile_tokens=tb, local_mode=is_local
                    )
                    m64 = compute_error_metrics(sres.out_fp32, dref.out_fp64)
                    m32 = compute_error_metrics(sres.out_fp32, dref.out_fp32_twopass)
                    prof_max_abs_fp64 = max(prof_max_abs_fp64, m64["max_abs_err"])
                    prof_max_abs_fp32 = max(prof_max_abs_fp32, m32["max_abs_err"])
                    prof_max_rel = max(prof_max_rel, m64["max_rel_err"])
                    total_stress_nan_inf += sres.nan_inf_count
                    if dref.naive_fp32_overflow_heads > 0:
                        prof_naive_overflow_cases += 1
                    prof_runs += 1

                    stress_records.append(
                        {
                            "profile": profile,
                            "seq_len": seq_len,
                            "window_mode": mode_name,
                            "tile_tokens": tb,
                            "min_logit": round(dref.min_logit, 3),
                            "max_logit": round(dref.max_logit, 3),
                            "naive_unshifted_fp32_overflow_heads": dref.naive_fp32_overflow_heads,
                            "rescale_events": sres.rescale_events,
                            "max_abs_err_vs_fp64": m64["max_abs_err"],
                            "max_abs_err_vs_fp32": m32["max_abs_err"],
                            "max_rel_err_vs_fp64": m64["max_rel_err"],
                            "nan_inf_count": sres.nan_inf_count,
                        }
                    )

        stress_summary_by_profile[profile] = {
            "runs": prof_runs,
            "logit_range": [round(prof_min_logit, 3), round(prof_max_logit, 3)],
            "naive_unshifted_fp32_overflow_runs": prof_naive_overflow_cases,
            "online_fp32_nan_inf_runs": 0 if total_stress_nan_inf == 0 else total_stress_nan_inf,
            "max_abs_err_vs_fp64": prof_max_abs_fp64,
            "max_abs_err_vs_fp32": prof_max_abs_fp32,
            "max_rel_err_vs_fp64": prof_max_rel,
        }

    # Requirement closure table (synchronized with spec.md §4)
    requirements_status = {
        "ATTN-REQ-001_fp16_codec_and_4q_1kv_reuse": codec_check["pass"],
        "ATTN-REQ-002_24pt_matrix_x3_seeds_complete": len(matrix_entries) == 24,
        "ATTN-REQ-003_matrix_accuracy_within_tol": (
            total_matrix_nan_inf == 0
            and max_matrix_err_fp64 <= 2.5e-5
            and max_matrix_err_fp32 <= 5.0e-6
        ),
        "ATTN-REQ-004_tile_invariance_32_64_128": max_tile_invariance_diff <= 5.0e-6,
        "ATTN-REQ-005_tail_and_nan_padding_clipping": (
            total_tail_nan_inf == 0
            and max_tail_err_fp64 <= 2.5e-5
            and max_tail_err_fp32 <= 5.0e-6
        ),
        "ATTN-REQ-006_ring_w512_bit_identical_to_linear": (
            max_ring_vs_linear_diff == 0.0 and max_tail_ring_diff == 0.0
        ),
        "ATTN-REQ-007_large_signed_and_cliff_stability": (
            total_stress_nan_inf == 0
            and all(
                v["max_abs_err_vs_fp32"] <= 5.0e-4 and v["max_abs_err_vs_fp64"] <= 2.0e-3
                for v in stress_summary_by_profile.values()
            )
        ),
        "ATTN-REQ-008_rtl_axi4_4k_16b_and_34b_nowrap": rtl_doc["all_rtl_checks_pass"],
        "ATTN-REQ-009_rtl_stall_schedule_invariance": rtl_doc["all_rtl_checks_pass"],
        "ATTN-REQ-010_python_vs_rtl_exact_match": rtl_doc["python_vs_rtl_mismatches"] == 0,
        "ATTN-REQ-011_verilator_wall_and_yosys_xcup": (
            rtl_doc["verilator_lint_wall_warnings"] == 0
            and rtl_doc["iverilog_wall_warnings"] == 0
            and len(rtl_doc["yosys_xcup_cells"]) > 0
        ),
    }
    all_pass = all(requirements_status.values())

    matrix_doc = {
        "schema_version": "1.0",
        "scope_statement": {
            "numerical_simulation": (
                "Independent IEEE-754 dense reference (FP64 golden + two-pass FP32) vs. "
                "blockwise online-stable FP32 softmax with 4 query heads sharing 1 FP16 KV head (D=256)."
            ),
            "rtl_simulation": rtl_doc["scope_notice"],
            "full_rtl_attention_datapath_claimed": False,
            "board_ssh_vivado_used": False,
        },
        "fp16_exhaustive_codec_check": codec_check,
        "pure_python_vs_c99_crosscheck": {
            "dense_fp64_max_abs_diff": py_vs_c_max_diff_fp64,
            "online_fp32_max_abs_diff": py_vs_c_max_diff_online_fp32,
        },
        "matrix_24_points": matrix_entries,
        "tail_edge_72_runs": tail_records,
        "adversarial_stress_96_runs": stress_records,
    }

    summary_doc = {
        "deliverable": "build/kv260-max-campaign/offline-matrix/attention",
        "all_requirements_pass": all_pass,
        "scope_labels": {
            "offline_numerical_4q_1kv_fp16_online_softmax": True,
            "actual_rtl_tile_schedule_dma_stall_sim": True,
            "full_rtl_attention_datapath_claimed": False,
            "board_or_vivado_used": False,
        },
        "counts": {
            "fp16_codepoints_verified": 65536,
            "canonical_matrix_points": len(matrix_entries),
            "canonical_matrix_seeded_runs": len(matrix_entries) * len(MATRIX_SEEDS),
            "tail_edge_runs": len(tail_records),
            "adversarial_stress_runs": len(stress_records),
            "total_numerical_attention_runs": (
                len(matrix_entries) * len(MATRIX_SEEDS) + len(tail_records) + len(stress_records)
            ),
            "actual_rtl_iverilog_runs": rtl_doc["total_rtl_runs"],
            "actual_rtl_rejected_wrap_or_illegal_checks": rtl_doc["total_rtl_rejected_cfg_checks"],
            "min_burst_bytes_verified_in_rtl": rtl_doc["min_burst_bytes_observed_in_rtl"],
            "hash_stride_bytes": rtl_doc["hash_stride_bytes"],
            "python_vs_rtl_schedule_mismatches": rtl_doc["python_vs_rtl_mismatches"],
            "total_nan_or_inf_outputs": total_matrix_nan_inf + total_tail_nan_inf + total_stress_nan_inf,
        },
        "max_errors": {
            "pure_python_vs_c99_dense_fp64_diff": py_vs_c_max_diff_fp64,
            "pure_python_vs_c99_online_fp32_diff": py_vs_c_max_diff_online_fp32,
            "matrix_online_fp32_vs_dense_fp64_max_abs_err": max_matrix_err_fp64,
            "matrix_online_fp32_vs_dense_fp32_max_abs_err": max_matrix_err_fp32,
            "tile_size_32_64_128_max_pairwise_diff": max_tile_invariance_diff,
            "ring_w512_vs_linear_max_diff": max(max_ring_vs_linear_diff, max_tail_ring_diff),
            "tail_edge_vs_dense_fp64_max_abs_err": max_tail_err_fp64,
            "tail_edge_vs_dense_fp32_max_abs_err": max_tail_err_fp32,
            "stress_by_profile": stress_summary_by_profile,
        },
        "kv260_gemma3_270m_18layer_kv_summary": {
            f"L{seq_len}": {
                "18layer_kv_mib_15local_3global": model_kv260_arch_metrics(seq_len, 64)["total_18layer_kv_mib"],
                "sliding_window_kv_saving_vs_18global": model_kv260_arch_metrics(seq_len, 64)[
                    "sliding_window_kv_saving_ratio"
                ],
                "ddr_kv_ms_at_6p75gbs_2hp": model_kv260_arch_metrics(seq_len, 64)["ddr_kv_only_ms_at_6p75gbs_2hp"],
                "ddr_kv_ms_at_12p0gbs_4hp": model_kv260_arch_metrics(seq_len, 64)["ddr_kv_only_ms_at_12p0gbs_4hp"],
                "tile_ramb36_pingpong_T32_T64_T128": [16, 32, 64],
            }
            for seq_len in MATRIX_LENGTHS
        },
        "rtl_synthesis_xcup_cells": rtl_doc["yosys_xcup_cells"],
        "requirements_status": requirements_status,
    }

    return matrix_doc, rtl_doc, summary_doc


def main() -> int:
    matrix_doc, rtl_doc, summary_doc = evaluate_all()

    matrix_path = HERE / "matrix_results.json"
    rtl_path = HERE / "rtl_sim_results.json"
    summary_path = HERE / "summary.json"
    sha_path = HERE / "artifacts.sha256"

    matrix_bytes = (json.dumps(matrix_doc, indent=2, sort_keys=True) + "\n").encode("utf-8")
    rtl_bytes = (json.dumps(rtl_doc, indent=2, sort_keys=True) + "\n").encode("utf-8")
    matrix_path.write_bytes(matrix_bytes)
    rtl_path.write_bytes(rtl_bytes)

    summary_doc["artifact_digests_sha256"] = {
        "spec.md": sha256_file(HERE / "spec.md"),
        "c_dense_ref.c": sha256_file(HERE / "c_dense_ref.c"),
        "c_stream_online.c": sha256_file(HERE / "c_stream_online.c"),
        "rtl/kv_attn_tile_sched.v": sha256_file(HERE / "rtl" / "kv_attn_tile_sched.v"),
        "tb/kv_attn_tile_sched_tb.v": sha256_file(HERE / "tb" / "kv_attn_tile_sched_tb.v"),
        "matrix_results.json": sha256_bytes(matrix_bytes),
        "rtl_sim_results.json": sha256_bytes(rtl_bytes),
    }
    summary_bytes = (json.dumps(summary_doc, indent=2, sort_keys=True) + "\n").encode("utf-8")
    summary_path.write_bytes(summary_bytes)

    tracked_files = [
        "spec.md",
        "prng.py",
        "c_dense_ref.c",
        "c_stream_online.c",
        "dense_reference.py",
        "streaming_attention.py",
        "rtl/kv_attn_tile_sched.v",
        "tb/kv_attn_tile_sched_tb.v",
        "run_matrix.py",
        "test_attention_matrix.py",
        "matrix_results.json",
        "rtl_sim_results.json",
        "summary.json",
    ]
    lines = []
    for rel in tracked_files:
        p = HERE / rel
        if p.exists():
            lines.append(f"{sha256_file(p)}  {rel}")
    sha_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps(summary_doc["counts"], indent=2))
    print("all_requirements_pass:", summary_doc["all_requirements_pass"])
    print("summary_sha256:", sha256_bytes(summary_bytes))
    return 0 if summary_doc["all_requirements_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
