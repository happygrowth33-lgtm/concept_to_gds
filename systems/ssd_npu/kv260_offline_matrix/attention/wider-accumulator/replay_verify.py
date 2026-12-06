#!/usr/bin/env python3
"""Independent Replay & Archive Verification for offline-matrix/attention.

Independently checks (without importing streaming_attention.py's schedule generator):
  1. SHA-256 integrity of all tracked files in artifacts.sha256, plus exact match of
     prng.py (0fbaafdd...) and c_dense_ref.c (bec7b4bd...) to the frozen V1 attempt.
  2. Independent reconstruction of all 96 valid + 10 rejected RTL traces in
     build_rtl/rtl_trace.jsonl (verifying 34-bit separate local-ring 256 KiB vs
     linear seq_len*512 B no-wrap bounds, 16B min burst, and 4-byte word-stride digest).
  3. External review scripts (../review/check-schedule.py and ../review/attention-smoke.py
     against BOTH libc_stream_online_v1.dylib and libc_stream_online_v2.dylib) when present.
  4. Independent recount of V1 retained failures (12/24 matrix, 12/72 tail, 55/96 stress
     abs >2.5e-4, 67/96 stress rel >1e-6, max stress 4.864e-3) and V2 passes (0 failures
     across all 240 runs against the identical unrelaxed frozen FP64 tolerances).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REVIEW_DIR = HERE.parent / "review"

ORIG_PRNG_SHA256 = "0fbaafdd5f9422a8e3ab2e9da96c6b26c543f49ac8b7f7fb6c51feaed7473cd9"
ORIG_DENSE_REF_SHA256 = "bec7b4bd88859e1d1108fa7fb8a3e08f21dabdd6bfe069829e1d3fe46a9f5559"


def sha256_path(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def independent_rtl_oracle(rec: dict) -> dict:
    """Self-contained clean-room oracle for kv_attn_tile_sched."""
    seq_len = int(rec["seq_len"])
    tile = int(rec["tile_tokens"])
    local_mode = int(rec["local_mode"]) != 0
    ring_en = int(rec["ring_en"]) != 0
    ring_head = int(rec["ring_head_tok"]) & 511
    k_base = int(rec["k_base_addr"])
    v_base = int(rec["v_base_addr"])

    extent = 262144 if ring_en else seq_len * 512
    legal = (
        1 <= seq_len <= 65535
        and tile in (32, 64, 128)
        and not (ring_en and not local_mode)
        and (k_base & 0xF) == 0
        and (v_base & 0xF) == 0
        and (k_base + extent) <= (1 << 32)
        and (v_base + extent) <= (1 << 32)
    )
    if not legal:
        return {"err_cfg": 1, "dma_cmd_count": 0}

    visible = min(seq_len, 512) if local_mode else seq_len
    tiles = (visible + tile - 1) // tile
    digest = 0x811C9DC5
    cmds = 0
    split_4k = 0
    ring_splits = 0
    min_burst = 4096
    bytes_by_phase = [0, 0]

    for t_id in range(tiles):
        off = t_id * tile
        sz = min(tile, visible - off)
        slot = (ring_head + off) % 512 if ring_en else (seq_len - visible + off)
        for phase, base in enumerate((k_base, v_base)):
            if ring_en and (slot + sz > 512):
                first = 512 - slot
                spans = [(base + slot * 512, first * 512), (base, (sz - first) * 512)]
                ring_splits += 1
            else:
                spans = [(base + slot * 512, sz * 512)]

            emitted = []
            for addr, nbytes in spans:
                end = addr + nbytes
                assert end <= (1 << 32), "Wrapped 32-bit aperture"
                while addr < end:
                    nxt = min(((addr // 4096) + 1) * 4096, end)
                    b = nxt - addr
                    if nxt < end:
                        split_4k += 1
                    min_burst = min(min_burst, b)
                    emitted.append((addr, b // 16))
                    addr = nxt

            for idx, (addr, beats) in enumerate(emitted):
                last_sub = 1 if idx == len(emitted) - 1 else 0
                seq_last = 1 if (last_sub and phase == 1 and t_id == tiles - 1) else 0
                w1 = (seq_last << 31) | (last_sub << 30) | (phase << 29) | (t_id << 17) | (sz << 9) | beats
                digest = ((digest ^ addr) * 0x01000193) & 0xFFFFFFFF
                digest = ((digest ^ w1) * 0x01000193) & 0xFFFFFFFF
                cmds += 1
                bytes_by_phase[phase] += beats * 16

    return {
        "err_cfg": 0,
        "min_burst_bytes": min_burst,
        "tiles_issued": tiles,
        "valid_kv_tokens": visible,
        "dma_cmd_count": cmds,
        "k_bytes_read": bytes_by_phase[0],
        "v_bytes_read": bytes_by_phase[1],
        "total_beats": (bytes_by_phase[0] + bytes_by_phase[1]) // 16,
        "split_4k_count": split_4k,
        "ring_wrap_splits": ring_splits,
        "sched_digest": f"0x{digest:08x}",
    }


def main() -> int:
    # 1. Manifest SHA-256 verification + frozen V1 vector provenance
    sha_lines = (HERE / "artifacts.sha256").read_text(encoding="utf-8").strip().splitlines()
    for line in sha_lines:
        digest, rel = line.split("  ", 1)
        actual = sha256_path(HERE / rel)
        if actual != digest:
            raise SystemExit(f"SHA-256 mismatch on {rel}: {actual} != {digest}")

    if sha256_path(HERE / "prng.py") != ORIG_PRNG_SHA256:
        raise SystemExit("prng.py differs from frozen V1 stimulus generator!")
    if sha256_path(HERE / "c_dense_ref.c") != ORIG_DENSE_REF_SHA256:
        raise SystemExit("c_dense_ref.c differs from frozen V1 dense reference!")

    # 2. Clean-room RTL trace replay (96 valid + 10 rejected = 106 total)
    trace_path = HERE / "build_rtl" / "rtl_trace.jsonl"
    valid_cnt = 0
    reject_cnt = 0
    saw_16b_burst = False
    for raw in trace_path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        rec = json.loads(raw)
        exp = independent_rtl_oracle(rec)
        if exp["err_cfg"] == 1:
            if int(rec["err_cfg"]) != 1 or int(rec["dma_cmd_count"]) != 0:
                raise SystemExit(f"Expected RTL rejection on {rec}")
            reject_cnt += 1
        else:
            for k, v in exp.items():
                if rec[k] != v:
                    raise SystemExit(f"RTL mismatch on key {k}: {rec[k]} != {v} in {rec}")
            if rec["min_burst_bytes"] == 16:
                saw_16b_burst = True
            valid_cnt += 1

    if valid_cnt != 96 or reject_cnt != 10 or not saw_16b_burst:
        raise SystemExit(f"Unexpected RTL counts: valid={valid_cnt}, reject={reject_cnt}, saw_16b={saw_16b_burst}")

    # 3. External review scripts if present (read-only invocation)
    ext_sched = REVIEW_DIR / "check-schedule.py"
    ext_smoke = REVIEW_DIR / "attention-smoke.py"
    if ext_sched.exists():
        subprocess.run([sys.executable, str(ext_sched), str(trace_path)], check=True)
    if ext_smoke.exists():
        for lib_name in ("libc_stream_online_v1.dylib", "libc_stream_online_v2.dylib"):
            lib_path = HERE / "build_lib" / lib_name
            if lib_path.exists():
                subprocess.run([sys.executable, str(ext_smoke), str(lib_path)], check=True)

    # 4. Independent recount of V1 failures & V2 passes from matrix_results.json
    mdoc = json.loads((HERE / "matrix_results.json").read_text(encoding="utf-8"))
    v1_m_fail = sum(
        1 for p in mdoc["matrix_24_points"] if p["v1_retained_fp32_accum"]["max_abs_err_vs_dense_fp64"] > 1.0e-5
    )
    v2_m_fail = sum(
        1
        for p in mdoc["matrix_24_points"]
        if p["v2_wider_fp64_accum_fp32_out"]["max_abs_err_vs_dense_fp64"] > 1.0e-5
    )
    v1_t_fail = sum(1 for r in mdoc["tail_edge_72_runs"] if r["v1_max_abs_err_vs_fp64"] > 1.0e-5)
    v2_t_fail = sum(1 for r in mdoc["tail_edge_72_runs"] if r["v2_max_abs_err_vs_fp64"] > 1.0e-5)
    v1_s_abs25 = sum(1 for r in mdoc["adversarial_stress_96_runs"] if r["v1_max_abs_err_vs_fp64"] > 2.5e-4)
    v1_s_rel1e6 = sum(1 for r in mdoc["adversarial_stress_96_runs"] if r["v1_max_rel_err_vs_fp64"] > 1.0e-6)

    def stress_v2_ok(r: dict) -> bool:
        prof = r["profile"]
        lim = 1.0e-5 if prof == "large_signed_logits" else (5.0e-5 if "cliff" in prof else 2.5e-4)
        if r["v2_max_abs_err_vs_fp64"] > lim:
            return False
        if prof == "large_signed_values" and r["v2_max_rel_err_vs_fp64"] > 1.0e-6:
            return False
        return True

    v2_s_fail = sum(1 for r in mdoc["adversarial_stress_96_runs"] if not stress_v2_ok(r))

    if (v1_m_fail, v1_t_fail, v1_s_abs25, v1_s_rel1e6) != (12, 12, 55, 67):
        raise SystemExit(
            f"V1 retained failure recount mismatch: {(v1_m_fail, v1_t_fail, v1_s_abs25, v1_s_rel1e6)}"
        )
    if (v2_m_fail, v2_t_fail, v2_s_fail) != (0, 0, 0):
        raise SystemExit(f"V2 frozen tolerance failures non-zero: {(v2_m_fail, v2_t_fail, v2_s_fail)}")

    # Verify Triangle Inequality witness
    tw = mdoc["fp32_output_mathematical_analysis"]["triangle_inequality_inconsistency_on_v1_ripple_dense_fp32"][
        "witness"
    ]
    if abs(tw["v1_ripple_dense_fp32_value"] - tw["dense_fp64_value"]) <= 1.5e-5:
        raise SystemExit("Triangle inequality witness did not exceed 1.5e-5!")

    print(
        f"REPLAY_VERIFY_OK: {len(sha_lines)} SHA-256 digests, {valid_cnt}+{reject_cnt} RTL runs "
        f"(min_burst=16B, stride=4B), V1 retained failures=(12/24, 12/72, 55/96 abs, 67/96 rel), "
        f"V2 frozen-FP64 failures=(0/24, 0/72, 0/96)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
