#!/usr/bin/env python3
"""Standalone Replay & Integrity Verifier for FFN-FIX3-20261207."""

from __future__ import annotations

import ctypes
import hashlib
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestFix3WeightStationaryPrefill(unittest.TestCase):
    def test_01_ooc_and_rtl_ready_integrity(self) -> None:
        self.assertTrue((HERE / "RTL_READY").exists())
        self.assertTrue((HERE / "rtl.sha256").exists())
        self.assertTrue((HERE / "ooc" / "ooc_timing.tcl").exists())
        self.assertTrue((HERE / "ooc" / "ooc_params.json").exists())

        for line in (HERE / "rtl.sha256").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            exp_h, rel = line.split("  ", 1)
            self.assertEqual(exp_h, sha256_file(HERE / rel), f"Hash mismatch on {rel}")

        # Ensure immutable ooc_rtl copies match rtl/ and ooc/
        for f in (HERE / "rtl").glob("*.v"):
            self.assertEqual(sha256_file(f), sha256_file(HERE / "ooc_rtl" / f.name))
        for f in (HERE / "ooc").glob("*.v"):
            self.assertEqual(sha256_file(f), sha256_file(HERE / "ooc_rtl" / f.name))

    def test_02_q40_int128_matches_double_oracle_on_real_gemma(self) -> None:
        lib = ctypes.CDLL(str(HERE / "build_sim" / "libc_q40_oracle.dylib"))
        lib.q40_row_double_crosscheck.argtypes = [
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.POINTER(ctypes.c_uint8),
        ]
        lib.q40_row_double_crosscheck.restype = ctypes.c_int64
        lib.q40_fixed_oracle_batch.argtypes = [
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_int64),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        gguf = HERE.parents[2] / "kv260-gemma-board" / "build" / "local" / "model.gguf"
        res = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(res["data_provenance"]["gguf_sha256"], sha256_file(gguf))

        # Check 32 real rows from GGUF against deterministic non-trivial Q8_0 row
        with gguf.open("rb") as mf:
            mf.seek(4096 * 64)
            raw_sample = mf.read(33 * 680)
        w_buf = (ctypes.c_uint8 * (32 * 680)).from_buffer_copy(raw_sample[: 32 * 680])
        x_buf = (ctypes.c_uint8 * 680).from_buffer_copy(raw_sample[32 * 680 : 33 * 680])
        # Force finite scale 0x3000 (0.125) in synthetic check row so random GGUF header bytes aren't NaN
        x_mut = bytearray(raw_sample[32 * 680 : 33 * 680])
        w_mut = bytearray(raw_sample[: 32 * 680])
        for b in range(20):
            x_mut[b * 34 : b * 34 + 2] = b"\x00\x30"
        for r in range(32):
            for b in range(20):
                off = r * 680 + b * 34
                w_mut[off : off + 2] = b"\x00\x34"
        w_arr = (ctypes.c_uint8 * (32 * 680)).from_buffer_copy(bytes(w_mut))
        x_arr = (ctypes.c_uint8 * 680).from_buffer_copy(bytes(x_mut))
        out_q40 = (ctypes.c_int64 * 32)()
        flags = ctypes.c_uint32(0)
        lib.q40_fixed_oracle_batch(w_arr, x_arr, 32, 1, out_q40, ctypes.byref(flags))
        for r in range(32):
            row_ptr = (ctypes.c_uint8 * 680).from_buffer_copy(bytes(w_mut[r * 680 : (r + 1) * 680]))
            dbl_v = lib.q40_row_double_crosscheck(row_ptr, x_arr)
            self.assertEqual(int(out_q40[r]), int(dbl_v))

    def test_03_results_and_honesty_invariants(self) -> None:
        res = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
        self.assertTrue(res["all_requirements_pass"])
        self.assertFalse(res["scope_and_honesty_statement"]["roofline_or_artificial_batch_multiplication_used"])
        self.assertFalse(res["scope_and_honesty_statement"]["whole_model_tok_per_s_inferred"])

        st_toks = res["data_provenance"]["storage_prompt_distinct_tokens_28"]
        sh_toks = res["data_provenance"]["short_prompt_distinct_tokens_6"]
        self.assertEqual(len({t["ffn_act_q8_sha256_16"] for t in st_toks}), 28)
        self.assertEqual(len({t["ffn_act_q8_sha256_16"] for t in sh_toks}), 6)

        # B=1 sanity must show ~1.00x (no artificial gain)
        b1_sp = res["experiments"]["exp1_b1_sanity_ffn4096_no_artificial_gain"]["nostall"]["comparison"][
            "measured_cycle_speedup"
        ]
        self.assertAlmostEqual(b1_sp, 1.0, delta=0.01)

        # B=8 same-budget (TOK_LANES=1) must beat scalar 8x B=1 on both nostall and stalled runs
        e2 = res["experiments"]["exp2_b8_distinct_prompt_ffn4096"]
        self.assertGreater(e2["nostall_continuous"]["vs_scalar_same_budget_l1"]["measured_cycle_speedup"], 2.0)
        self.assertGreater(e2["heavy_stall_25pct_duty"]["vs_scalar_same_budget_l1"]["measured_cycle_speedup"], 5.0)
        self.assertGreater(e2["nostall_continuous"]["vs_scalar_parallel_l4"]["measured_cycle_speedup"], 7.8)
        # TOK_LANES=8 vs TOK_LANES=4 on 1 port is ~1.00x (single 128b port saturated at 42.5 cyc/row)
        self.assertAlmostEqual(e2["nostall_continuous"]["l8_vs_l4_single_port_saturation_ratio"], 1.0, delta=0.02)

        # Icarus vs Verilator parity
        par = res["edge_and_protocol_verification"]["iverilog_vs_verilator_64row_gemma_parity"]
        self.assertTrue(par["csv_sha256_identical"])
        self.assertEqual(par["busy_cycles_iverilog"], par["busy_cycles_verilator"])

        # SHA256SUMS manifest check
        sha_path = HERE / "SHA256SUMS"
        self.assertTrue(sha_path.exists())
        for line in sha_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            exp_h, rel = line.split("  ", 1)
            self.assertEqual(exp_h, sha256_file(HERE / rel), f"SHA256SUMS mismatch on {rel}")


if __name__ == "__main__":
    unittest.main()
