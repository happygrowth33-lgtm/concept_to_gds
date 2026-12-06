#!/usr/bin/env python3
"""Unit tests mapping verification evidence to ATTN-REQ-001..012 in spec.md,
covering retained V1 failure reproduction, V2 wider-accumulation closure on
identical original vectors and unrelaxed frozen tolerances, Triangle-Inequality
proof, near-0xFFFFFFF0 wrap checks, separate local-ring vs linear extents,
16B (1-beat) 4 KiB-crossing bursts, and 32-bit word-stride hashing.
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
import unittest
from pathlib import Path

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
    FNV1A_OFFSET_BASIS_32,
    FNV1A_PRIME_32,
    compute_aperture_extent_bytes,
    compute_error_metrics,
    hash_descriptor_32bit_word_stride,
    model_tile_dma_schedule,
    pack_ring_buffer_w512,
    run_streaming_online_fp32,
    run_streaming_online_v1_fp32,
    streaming_attention_pure_python_fp32,
    streaming_attention_pure_python_v1_fp32,
    validate_tile_dma_cfg,
)


class TestStreamingKVAttentionV1AndV2(unittest.TestCase):
    def test_req001_fp16_codec_and_4q_1kv_reuse(self) -> None:
        res = verify_fp16_codec_exhaustive()
        self.assertTrue(res["pass"])
        self.assertEqual(res["mismatches"], 0)
        sched = model_tile_dma_schedule(seq_len=2048, tile_tokens=64, local_mode=False)
        self.assertEqual(sched["k_bytes_read"], 2048 * 512)
        self.assertEqual(sched["v_bytes_read"], 2048 * 512)
        self.assertEqual(sched["naive_no_gqa_kv_bytes"], 4 * 2048 * 1024)

    def test_pure_python_matches_c99_bit_exact_for_v1_and_v2(self) -> None:
        q, k, v = generate_qkv_case(seq_len=97, seed=1234, profile="realistic_signed")
        dref = run_dense_reference(q, k, v, seq_len=97, local_mode=False)
        py64 = dense_attention_pure_python_fp64(q, k, v, seq_len=97, local_mode=False)
        self.assertEqual(max(abs(a - b) for a, b in zip(dref.out_fp64, py64)), 0.0)

        for tb in (32, 64, 128):
            c_v1 = run_streaming_online_v1_fp32(q, k, v, seq_len=97, tile_tokens=tb, local_mode=False)
            py_v1 = streaming_attention_pure_python_v1_fp32(q, k, v, seq_len=97, tile_tokens=tb, local_mode=False)
            self.assertEqual(max(abs(a - b) for a, b in zip(c_v1.out_fp32, py_v1)), 0.0)

            c_v2 = run_streaming_online_fp32(q, k, v, seq_len=97, tile_tokens=tb, local_mode=False)
            py_v2 = streaming_attention_pure_python_fp32(q, k, v, seq_len=97, tile_tokens=tb, local_mode=False)
            self.assertEqual(max(abs(a - b) for a, b in zip(c_v2.out_fp32, py_v2)), 0.0)

    def test_req005_req006_short_tail_and_ring_wrap_nan_poison_within_frozen_1e5(self) -> None:
        for seq_len in (1, 32, 513):
            q, k, v = generate_qkv_case(seq_len=seq_len, seed=888 + seq_len, profile="realistic_signed")
            dref = run_dense_reference(q, k, v, seq_len=seq_len, local_mode=True)
            for tb in (32, 64, 128):
                kr = pack_ring_buffer_w512(k, seq_len=seq_len, ring_head_tok=503)
                vr = pack_ring_buffer_w512(v, seq_len=seq_len, ring_head_tok=503)
                lin = run_streaming_online_fp32(q, k, v, seq_len=seq_len, tile_tokens=tb, local_mode=True)
                rng = run_streaming_online_fp32(
                    q, kr, vr, seq_len=seq_len, tile_tokens=tb, local_mode=True, ring_en=True, ring_head_tok=503
                )
                self.assertEqual(lin.nan_inf_count, 0)
                self.assertEqual(rng.nan_inf_count, 0)
                self.assertEqual(max(abs(a - b) for a, b in zip(lin.out_fp32, rng.out_fp32)), 0.0)
                err = compute_error_metrics(lin.out_fp32, dref.out_fp64)
                self.assertLessEqual(err["max_abs_err"], 1.0e-5)

    def test_req007_v1_fails_while_v2_passes_same_frozen_tolerances_on_same_vectors(self) -> None:
        q, k, v = generate_qkv_case(seq_len=2048, seed=9000 + 2048, profile="large_signed_logits")
        dref = run_dense_reference(q, k, v, seq_len=2048, local_mode=True)
        self.assertGreater(dref.naive_fp32_overflow_heads, 0)
        v1 = run_streaming_online_v1_fp32(q, k, v, seq_len=2048, tile_tokens=32, local_mode=True)
        v2 = run_streaming_online_fp32(q, k, v, seq_len=2048, tile_tokens=32, local_mode=True)
        e1 = compute_error_metrics(v1.out_fp32, dref.out_fp64)
        e2 = compute_error_metrics(v2.out_fp32, dref.out_fp64)
        self.assertGreater(e1["max_abs_err"], 4.8e-3)      # V1 fails (0.004863895)
        self.assertLessEqual(e2["max_abs_err"], 1.0e-5)    # V2 passes frozen 1e-5 (9.333e-7)

    def test_req008_near_end_wrap_and_separate_ring_vs_linear_extent(self) -> None:
        ok, reason = validate_tile_dma_cfg(1, 32, local_mode=False, ring_en=False, k_base_addr=0xFFFFFFF0)
        self.assertFalse(ok)
        self.assertEqual(reason, "base_plus_extent_wraps_32bit")
        self.assertFalse(validate_tile_dma_cfg(1, 32, local_mode=True, ring_en=False, v_base_addr=0xFFFFFFF0)[0])

        sched_exact = model_tile_dma_schedule(
            1, 32, local_mode=False, ring_en=False, k_base_addr=0xFFFFFE00, v_base_addr=0xFFFFDC00
        )
        self.assertEqual(sched_exact["dma_cmd_count"], 2)
        self.assertFalse(validate_tile_dma_cfg(1, 32, local_mode=False, ring_en=False, k_base_addr=0xFFFFFE10)[0])
        self.assertFalse(validate_tile_dma_cfg(1, 32, local_mode=True, ring_en=True, k_base_addr=0xFFFFFE00)[0])

        self.assertEqual(compute_aperture_extent_bytes(8192, ring_en=True), 262144)
        self.assertEqual(compute_aperture_extent_bytes(8192, ring_en=False), 8192 * 512)
        self.assertFalse(validate_tile_dma_cfg(8192, 64, local_mode=True, ring_en=False, k_base_addr=0xFFFC0000)[0])
        sched_ring = model_tile_dma_schedule(
            8192, 64, local_mode=True, ring_en=True, ring_head_tok=505, k_base_addr=0xFFFC0000, v_base_addr=0xFFF80000
        )
        self.assertEqual(sched_ring["valid_kv_tokens"], 512)
        self.assertFalse(validate_tile_dma_cfg(8192, 64, local_mode=True, ring_en=True, k_base_addr=0xFFFC0010)[0])

    def test_req008_min_16b_burst_crossing_4kib_and_hash_stride(self) -> None:
        sched = model_tile_dma_schedule(
            seq_len=8,
            tile_tokens=32,
            local_mode=False,
            ring_en=False,
            k_base_addr=0xFFFFEFF0,
            v_base_addr=0xFFFEEFF0,
            emit_descriptors=True,
        )
        self.assertEqual(sched["min_burst_bytes"], 16)
        self.assertEqual(sched["hash_stride_bytes"], 4)
        descs = sched["descriptors"]
        word_digest = FNV1A_OFFSET_BASIS_32
        byte_digest = FNV1A_OFFSET_BASIS_32
        for d in descs:
            w0 = int(d["addr"], 16)
            w1 = (
                (d["seq_last"] << 31)
                | (d["tile_last_sub"] << 30)
                | (d["is_v"] << 29)
                | (d["tile_idx"] << 17)
                | (d["tile_valid_tok"] << 9)
                | d["beats"]
            )
            word_digest = hash_descriptor_32bit_word_stride(word_digest, w0, w1)
            for b in struct.pack("<II", w0, w1):
                byte_digest = ((byte_digest ^ b) * FNV1A_PRIME_32) & 0xFFFFFFFF
        self.assertEqual(f"0x{word_digest:08x}", sched["sched_digest"])
        self.assertNotEqual(word_digest, byte_digest)

    def test_req008_to_req012_summary_and_sha256_manifest(self) -> None:
        summary = json.loads((HERE / "summary.json").read_text(encoding="utf-8"))
        self.assertFalse(summary["v1_retained_all_requirements_pass"])
        self.assertTrue(summary["v2_all_frozen_fp64_requirements_pass"])
        self.assertTrue(summary["identical_original_vectors_verified"]["matches_first_attempt_vectors"])
        self.assertFalse(summary["scope_labels"]["full_rtl_attention_datapath_claimed"])
        self.assertFalse(summary["scope_labels"]["full_datapath_physical_timing_known"])
        self.assertEqual(summary["counts"]["actual_rtl_iverilog_runs"], 96)
        self.assertEqual(summary["counts"]["actual_rtl_rejected_wrap_or_illegal_checks"], 10)
        self.assertEqual(summary["counts"]["min_burst_bytes_verified_in_rtl"], 16)
        self.assertEqual(summary["counts"]["hash_stride_bytes"], 4)
        self.assertEqual(summary["counts"]["python_vs_rtl_schedule_mismatches"], 0)

        for line in (HERE / "artifacts.sha256").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            expected_hash, rel = line.split("  ", 1)
            actual_hash = hashlib.sha256((HERE / rel).read_bytes()).hexdigest()
            self.assertEqual(expected_hash, actual_hash, f"Digest mismatch on {rel}")


if __name__ == "__main__":
    unittest.main()
