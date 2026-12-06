#!/usr/bin/env python3
"""Unit tests mapping verification evidence to ATTN-REQ-001..012 in spec.md,
including independent near-0xFFFFFFF0 / aperture-end wrap checks, separate
local-ring vs linear extents, 16B (1-beat) 4 KiB-crossing bursts, and 32-bit
word-stride descriptor hashing.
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
    streaming_attention_pure_python_fp32,
    validate_tile_dma_cfg,
)


class TestStreamingKVAttention(unittest.TestCase):
    def test_req001_fp16_codec_and_4q_1kv_reuse(self) -> None:
        res = verify_fp16_codec_exhaustive()
        self.assertTrue(res["pass"])
        self.assertEqual(res["mismatches"], 0)
        sched = model_tile_dma_schedule(seq_len=2048, tile_tokens=64, local_mode=False)
        self.assertEqual(sched["k_bytes_read"], 2048 * 512)
        self.assertEqual(sched["v_bytes_read"], 2048 * 512)
        self.assertEqual(sched["naive_no_gqa_kv_bytes"], 4 * 2048 * 1024)

    def test_pure_python_matches_c99_bit_exact(self) -> None:
        q, k, v = generate_qkv_case(seq_len=97, seed=1234, profile="realistic_signed")
        dref = run_dense_reference(q, k, v, seq_len=97, local_mode=False)
        py64 = dense_attention_pure_python_fp64(q, k, v, seq_len=97, local_mode=False)
        self.assertEqual(max(abs(a - b) for a, b in zip(dref.out_fp64, py64)), 0.0)

        for tb in (32, 64, 128):
            c_on = run_streaming_online_fp32(q, k, v, seq_len=97, tile_tokens=tb, local_mode=False)
            py_on = streaming_attention_pure_python_fp32(q, k, v, seq_len=97, tile_tokens=tb, local_mode=False)
            self.assertEqual(max(abs(a - b) for a, b in zip(c_on.out_fp32, py_on)), 0.0)

    def test_req005_req006_short_tail_and_ring_wrap_nan_poison(self) -> None:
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
                self.assertLessEqual(err["max_abs_err"], 2.5e-5)

    def test_req007_adversarial_large_signed_and_cliffs(self) -> None:
        for prof in ("large_signed_logits", "late_cliff_rescale", "early_cliff_decay"):
            q, k, v = generate_qkv_case(seq_len=513, seed=4242, profile=prof)
            dref = run_dense_reference(q, k, v, seq_len=513, local_mode=False)
            self.assertGreater(dref.naive_fp32_overflow_heads, 0)
            for tb in (32, 64, 128):
                sres = run_streaming_online_fp32(q, k, v, seq_len=513, tile_tokens=tb, local_mode=False)
                self.assertEqual(sres.nan_inf_count, 0)
                err32 = compute_error_metrics(sres.out_fp32, dref.out_fp32_twopass)
                err64 = compute_error_metrics(sres.out_fp32, dref.out_fp64)
                self.assertLessEqual(err32["max_abs_err"], 5.0e-4)
                self.assertLessEqual(err64["max_abs_err"], 2.0e-3)

    def test_req008_near_end_wrap_and_separate_ring_vs_linear_extent(self) -> None:
        # 1. Base at 0xFFFFFFF0 (16B below 4 GiB) MUST be rejected for any seq_len >= 1 (512B > 16B)
        ok, reason = validate_tile_dma_cfg(1, 32, local_mode=False, ring_en=False, k_base_addr=0xFFFFFFF0)
        self.assertFalse(ok)
        self.assertEqual(reason, "base_plus_extent_wraps_32bit")
        with self.assertRaises(ValueError):
            model_tile_dma_schedule(1, 32, local_mode=False, ring_en=False, k_base_addr=0xFFFFFFF0)

        ok_v, _ = validate_tile_dma_cfg(1, 32, local_mode=True, ring_en=False, v_base_addr=0xFFFFFFF0)
        self.assertFalse(ok_v)

        # 2. Exact linear ceiling: 0xFFFFFE00 + 512 == 0x1_0000_0000 -> VALID in linear, REJECTED in local-ring!
        sched_exact = model_tile_dma_schedule(
            1, 32, local_mode=False, ring_en=False, k_base_addr=0xFFFFFE00, v_base_addr=0xFFFFDC00, emit_descriptors=True
        )
        self.assertEqual(sched_exact["dma_cmd_count"], 2)
        self.assertEqual(sched_exact["descriptors"][0]["addr"], "0xfffffe00")
        self.assertEqual(sched_exact["descriptors"][0]["bytes"], 512)
        # +16B past exact ceiling -> REJECTED!
        self.assertFalse(validate_tile_dma_cfg(1, 32, local_mode=False, ring_en=False, k_base_addr=0xFFFFFE10)[0])
        # Same 0xFFFFFE00 in local-ring needs 256 KiB -> REJECTED!
        self.assertFalse(validate_tile_dma_cfg(1, 32, local_mode=True, ring_en=True, k_base_addr=0xFFFFFE00)[0])

        # 3. Separate local-ring (256 KiB) vs linear (seq_len * 512 = 4 MiB) extent at L=8192, base=0xFFFC0000:
        self.assertEqual(compute_aperture_extent_bytes(8192, ring_en=True), 262144)
        self.assertEqual(compute_aperture_extent_bytes(8192, ring_en=False), 8192 * 512)
        # Linear local_w512 (ring_en=False) at 0xFFFC0000 with L=8192 wraps -> REJECTED!
        self.assertFalse(
            validate_tile_dma_cfg(8192, 64, local_mode=True, ring_en=False, k_base_addr=0xFFFC0000)[0]
        )
        # Local-ring (ring_en=True) at 0xFFFC0000 with L=8192 fits [0xFFFC0000, 0x1_0000_0000) -> VALID!
        sched_ring = model_tile_dma_schedule(
            8192, 64, local_mode=True, ring_en=True, ring_head_tok=505, k_base_addr=0xFFFC0000, v_base_addr=0xFFF80000
        )
        self.assertEqual(sched_ring["valid_kv_tokens"], 512)
        self.assertEqual(sched_ring["ring_wrap_splits"], 2)
        # +16B past 0xFFFC0000 -> REJECTED even in local-ring!
        self.assertFalse(
            validate_tile_dma_cfg(8192, 64, local_mode=True, ring_en=True, k_base_addr=0xFFFC0010)[0]
        )

    def test_req008_min_16b_burst_crossing_4kib_and_hash_stride(self) -> None:
        # 16B below 0xFFFF_F000 with L=8 (4096 B) -> 16B (1-beat) burst + 4080B (255-beat) burst ending at 0xFFFF_FFF0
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
        self.assertEqual(sched["max_burst_bytes"], 4080)
        self.assertEqual(sched["split_4k_count"], 2)  # 1 split on K + 1 split on V
        descs = sched["descriptors"]
        self.assertEqual(descs[0]["addr"], "0xffffeff0")
        self.assertEqual(descs[0]["bytes"], 16)
        self.assertEqual(descs[0]["beats"], 1)
        self.assertEqual(descs[1]["addr"], "0xfffff000")
        self.assertEqual(descs[1]["bytes"], 4080)
        self.assertEqual(descs[1]["beats"], 255)

        # Verify 32-bit word-stride FNV-1a (hash_stride_bytes == 4) explicitly vs 1-byte stride
        self.assertEqual(sched["hash_stride_bytes"], 4)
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

    def test_req008_to_req012_artifacts_and_rtl_crosscheck(self) -> None:
        summary_path = HERE / "summary.json"
        matrix_path = HERE / "matrix_results.json"
        rtl_path = HERE / "rtl_sim_results.json"
        sha_path = HERE / "artifacts.sha256"

        self.assertTrue(summary_path.exists())
        self.assertTrue(matrix_path.exists())
        self.assertTrue(rtl_path.exists())
        self.assertTrue(sha_path.exists())

        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        self.assertTrue(summary["all_requirements_pass"])
        self.assertFalse(summary["scope_labels"]["full_rtl_attention_datapath_claimed"])
        self.assertEqual(summary["counts"]["canonical_matrix_points"], 24)
        self.assertEqual(summary["counts"]["actual_rtl_iverilog_runs"], 96)
        self.assertEqual(summary["counts"]["actual_rtl_rejected_wrap_or_illegal_checks"], 10)
        self.assertEqual(summary["counts"]["min_burst_bytes_verified_in_rtl"], 16)
        self.assertEqual(summary["counts"]["hash_stride_bytes"], 4)
        self.assertEqual(summary["counts"]["python_vs_rtl_schedule_mismatches"], 0)
        self.assertEqual(summary["counts"]["total_nan_or_inf_outputs"], 0)

        for line in sha_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            expected_hash, rel = line.split("  ", 1)
            actual_hash = hashlib.sha256((HERE / rel).read_bytes()).hexdigest()
            self.assertEqual(expected_hash, actual_hash, f"Digest mismatch on {rel}")


if __name__ == "__main__":
    unittest.main()
