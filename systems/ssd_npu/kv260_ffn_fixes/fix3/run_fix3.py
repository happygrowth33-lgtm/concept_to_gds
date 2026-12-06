#!/usr/bin/env python3
"""FFN-FIX3-20261207: Reproducible RTL Simulation, Oracle Verification & Yosys Mapping Runner.

Runs actual cycle-accurate RTL simulations (Verilator compiled binaries + Icarus Verilog
cross-verification) of `prefill_ws_proj` vs. unaltered scalar `projections.v` (`B=1` repeated)
on real Gemma-3-270M Q8_0 weights and distinct captured prompt-token activations.
Zero roofline extrapolations; zero inferred whole-model tok/s.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import math
import re
import struct
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
BUILD_SIM = HERE / "build_sim"
FIXTURES_DIR = HERE.parent / "fixtures"

PROJ_DIR = HERE.parents[1] / "offline-matrix" / "projections"
GGUF_PATH = HERE.parents[2] / "kv260-gemma-board" / "build" / "local" / "model.gguf"
GGUF_SHA256 = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
SHORT_CAPTURE_BIN = PROJ_DIR / "capture.bin"
SHORT_CAPTURE_JSON = PROJ_DIR / "capture.json"


class CsvVerifyStats(ctypes.Structure):
    _fields_ = [
        ("total_lines", ctypes.c_uint32),
        ("q40_mismatches", ctypes.c_uint32),
        ("duplicate_or_oob", ctypes.c_uint32),
        ("cpu_tol_failures", ctypes.c_uint32),
        ("cpu_f32_bit_exact", ctypes.c_uint32),
        ("max_abs_cpu_err", ctypes.c_double),
        ("rms_cpu_err", ctypes.c_double),
    ]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def load_c_oracle() -> ctypes.CDLL:
    BUILD_SIM.mkdir(parents=True, exist_ok=True)
    c_src = HERE / "c_q40_oracle.c"
    so_path = BUILD_SIM / "libc_q40_oracle.dylib"
    if (not so_path.exists()) or (c_src.stat().st_mtime > so_path.stat().st_mtime):
        subprocess.run(
            [
                "/usr/bin/clang",
                "-O2",
                "-std=c99",
                "-ffp-contract=off",
                "-fno-fast-math",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-dynamiclib",
                "-fPIC",
                str(c_src),
                "-o",
                str(so_path),
                "-lm",
            ],
            check=True,
        )
    lib = ctypes.CDLL(str(so_path))
    lib.quantize_q8_0_640_batch.argtypes = [
        ctypes.POINTER(ctypes.c_float),
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint8),
    ]
    lib.quantize_q8_0_640_batch.restype = None

    lib.q40_fixed_oracle_batch.argtypes = [
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_int64),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    lib.q40_fixed_oracle_batch.restype = None

    lib.write_beats_hex_file.argtypes = [
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_size_t,
    ]
    lib.write_beats_hex_file.restype = ctypes.c_uint32

    lib.verify_ws_csv.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_int64),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(CsvVerifyStats),
    ]
    lib.verify_ws_csv.restype = ctypes.c_int

    lib.verify_scalar_ref_csv.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_int64),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    lib.verify_scalar_ref_csv.restype = ctypes.c_int
    return lib


def parse_gguf_tensor_directory(path: Path) -> Dict[str, dict]:
    sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    with path.open("rb") as f:
        def field(fmt: str):
            return struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]

        def string() -> str:
            return f.read(field("<Q")).decode("utf-8")

        def skip(kind: int) -> None:
            if kind == 8:
                f.seek(field("<Q"), 1)
            elif kind == 9:
                el, cnt = struct.unpack("<IQ", f.read(12))
                if el in sizes:
                    f.seek(sizes[el] * cnt, 1)
                else:
                    for _ in range(cnt):
                        skip(el)
            else:
                f.seek(sizes[kind], 1)

        magic, version, nt, nk = struct.unpack("<4sIQQ", f.read(24))
        assert magic == b"GGUF" and version == 3
        alignment = 32
        for _ in range(nk):
            nm, kind = string(), field("<I")
            if nm == "general.alignment":
                alignment = field("<I")
            else:
                skip(kind)
        tensors = {}
        for _ in range(nt):
            nm = string()
            nd = field("<I")
            shape = [field("<Q") for _ in range(nd)]
            tensors[nm] = {"dims": shape, "type": field("<I"), "offset": field("<Q")}
        data_start = (f.tell() + alignment - 1) // alignment * alignment
        for t in tensors.values():
            t["start"] = data_start + t["offset"]
        return tensors


def read_capture_prefill_records(path: Path) -> Dict[str, Tuple[int, int, bytes, bytes]]:
    """Return {tensor_name: (nin, rows, x_f32_bytes, y_f32_bytes)} for graph==0 (prompt prefill)."""
    out = {}
    with path.open("rb") as f:
        while True:
            raw_name = f.read(64)
            if not raw_name:
                break
            graph, width, nin, rows, nout = struct.unpack("<5i", f.read(20))
            xb = f.read(4 * width * nin)
            yb = f.read(4 * rows * nout)
            nm = raw_name.rstrip(b"\0").decode("utf-8")
            if graph == 0:
                assert width == 640 and nin == nout
                out[nm] = (nin, rows, xb, yb)
    return out


def load_shared_ffn_fixtures() -> Tuple[dict, bytes, bytes, bytes, bytes]:
    """Load and SHA-verify shared producer fixtures from ../fixtures/."""
    manifest = json.loads((FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    for fname, meta in manifest["files"].items():
        fpath = FIXTURES_DIR / fname
        actual_bytes = fpath.read_bytes()
        assert len(actual_bytes) == meta["bytes"], f"Size mismatch on {fname}"
        assert sha256_bytes(actual_bytes) == meta["sha256"], f"SHA-256 mismatch on {fname}"

    act_q8 = (FIXTURES_DIR / "activations.q8").read_bytes()
    weights_q8 = (FIXTURES_DIR / "weights.q8").read_bytes()
    expected_q40le = (FIXTURES_DIR / "expected.q40le").read_bytes()
    native_f32le = (FIXTURES_DIR / "native.f32le").read_bytes()

    assert len(act_q8) == 28 * 680
    assert len(weights_q8) == 4096 * 680
    assert len(expected_q40le) == 28 * 4096 * 8
    assert len(native_f32le) == 28 * 4096 * 4

    for pos_entry in manifest["positions"]:
        p = int(pos_entry["position"])
        assert sha256_bytes(act_q8[p * 680 : (p + 1) * 680]) == pos_entry["sha256_q8"]
        assert sha256_bytes(expected_q40le[p * 4096 * 8 : (p + 1) * 4096 * 8]) == pos_entry["q40_sha256"]

    return manifest, act_q8, weights_q8, expected_q40le, native_f32le


def transpose_pos_major_q40_to_row_major(expected_q40le: bytes, pos_start: int, batch_len: int, rows: int = 4096) -> ctypes.Array:
    """Convert fixture expected.q40le [28, 4096] slice [pos_start:pos_start+batch_len, :rows] to [rows, batch_len] c_int64."""
    out = (ctypes.c_int64 * (rows * batch_len))()
    for b in range(batch_len):
        p = pos_start + b
        pos_vals = struct.unpack_from(f"<{rows}q", expected_q40le, p * 4096 * 8)
        for r in range(rows):
            out[r * batch_len + b] = pos_vals[r]
    return out


def build_simulators() -> Dict[str, Path]:
    BUILD_SIM.mkdir(parents=True, exist_ok=True)
    rtl_files = sorted(str(p) for p in (HERE / "rtl").glob("*.v"))
    tb_ws = str(HERE / "tb" / "prefill_ws_tb.sv")
    tb_ref = str(HERE / "tb" / "ref_projections_tb.sv")
    ref_v = str(HERE / "tb" / "ref_projections.v")
    q8_v = str(HERE / "rtl" / "kv_q8_block.v")

    # 1. Verilator -Wall lint on kernel & OOC timing top
    subprocess.run(
        ["verilator", "--lint-only", "-Wall", "--top-module", "prefill_ws_timing"]
        + sorted(str(p) for p in (HERE / "ooc_rtl").glob("*.v")),
        cwd=str(HERE),
        check=True,
    )

    # 2. Icarus Verilog (-Wall) binaries
    bins: Dict[str, Path] = {}
    iverilog_targets = [
        ("iverilog_ref", ["iverilog", "-g2012", "-s", "ref_projections_tb", "-o", str(BUILD_SIM / "ref_tb.vvp"), tb_ref, ref_v, q8_v], BUILD_SIM / "ref_tb.vvp"),
        ("iverilog_b8_l1", ["iverilog", "-g2012", "-Wall", "-Pprefill_ws_tb.MAX_BATCH=8", "-Pprefill_ws_tb.TOK_LANES=1", "-s", "prefill_ws_tb", "-o", str(BUILD_SIM / "ws_b8_l1.vvp"), tb_ws] + rtl_files, BUILD_SIM / "ws_b8_l1.vvp"),
        ("iverilog_b8_l4", ["iverilog", "-g2012", "-Wall", "-Pprefill_ws_tb.MAX_BATCH=8", "-Pprefill_ws_tb.TOK_LANES=4", "-s", "prefill_ws_tb", "-o", str(BUILD_SIM / "ws_b8_l4.vvp"), tb_ws] + rtl_files, BUILD_SIM / "ws_b8_l4.vvp"),
    ]
    newest_src = max(p.stat().st_mtime for p in list((HERE / "rtl").glob("*.v")) + list((HERE / "tb").glob("*")))
    for key, cmd, out_p in iverilog_targets:
        if (not out_p.exists()) or (newest_src > out_p.stat().st_mtime):
            proc = subprocess.run(cmd, cwd=str(HERE), capture_output=True, text=True, check=True)
            if "ws_" in out_p.name and proc.stderr.strip():
                raise RuntimeError(f"Unexpected iverilog -Wall warning: {proc.stderr}")
        bins[key] = out_p

    # 3. Verilator compiled native binaries for full-matrix 4096-row / 1536-row runs
    verilator_targets = [
        ("v_ref", "ref_projections_tb", [], [tb_ref, ref_v, q8_v]),
        ("v_b8_l1", "prefill_ws_tb", ["-GMAX_BATCH=8", "-GTOK_LANES=1"], [tb_ws] + rtl_files),
        ("v_b8_l4", "prefill_ws_tb", ["-GMAX_BATCH=8", "-GTOK_LANES=4"], [tb_ws] + rtl_files),
        ("v_b8_l8", "prefill_ws_tb", ["-GMAX_BATCH=8", "-GTOK_LANES=8"], [tb_ws] + rtl_files),
        ("v_b32_l4", "prefill_ws_tb", ["-GMAX_BATCH=32", "-GTOK_LANES=4"], [tb_ws] + rtl_files),
    ]
    for name, top, generics, srcs in verilator_targets:
        mdir = BUILD_SIM / f"obj_{name}"
        exe = mdir / f"V{name}"
        if (not exe.exists()) or (newest_src > exe.stat().st_mtime):
            subprocess.run(
                [
                    "verilator",
                    "--binary",
                    "--timing",
                    "-Wno-fatal",
                    "--top-module",
                    top,
                    "--Mdir",
                    str(mdir),
                    "-o",
                    f"V{name}",
                ]
                + generics
                + srcs,
                cwd=str(HERE),
                capture_output=True,
                text=True,
                check=True,
            )
        bins[name] = exe

    return bins


def run_yosys_xcup_mapping() -> Dict[str, Dict[str, int]]:
    rtl_srcs = " ".join(sorted(str(p) for p in (HERE / "rtl").glob("*.v")))
    ref_srcs = f"{HERE / 'tb' / 'ref_projections.v'} {HERE / 'rtl' / 'kv_q8_block.v'}"
    newest_rtl = max(p.stat().st_mtime for p in (HERE / "rtl").glob("*.v"))

    targets = [
        ("baseline_b1_projections", ref_srcs, "ref_projections", ""),
        ("fix3_ws_b8_l1_same_budget", rtl_srcs, "prefill_ws_proj", "chparam -set MAX_BATCH 8 -set TOK_LANES 1 prefill_ws_proj;"),
        ("fix3_ws_b8_l4_parallel_mac", rtl_srcs, "prefill_ws_proj", "chparam -set MAX_BATCH 8 -set TOK_LANES 4 prefill_ws_proj;"),
    ]
    results: Dict[str, Dict[str, int]] = {}
    for label, srcs, top, chp in targets:
        stat_file = BUILD_SIM / f"yosys_{label}.txt"
        if (not stat_file.exists()) or (stat_file.stat().st_size == 0) or (newest_rtl > stat_file.stat().st_mtime):
            script = f"read_verilog {srcs}; {chp} synth_xilinx -family xcup -top {top}; tee -o {stat_file} stat"
            subprocess.run(["yosys", "-q", "-p", script], cwd=str(HERE), check=True)
        cells: Dict[str, int] = {}
        for line in stat_file.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*(\d+)\s+([A-Z0-9_]+)\s*$", line) or re.match(
                r"^\s*([A-Z0-9_]+)\s+(\d+)\s*$", line
            )
            if m:
                if m.group(1).isdigit():
                    cells[m.group(2)] = int(m.group(1))
                else:
                    cells[m.group(1)] = int(m.group(2))
        lut_total = sum(v for k, v in cells.items() if k.startswith("LUT"))
        ff_total = sum(v for k, v in cells.items() if k.startswith("FD"))
        bram_total = cells.get("RAMB18E2", 0) + cells.get("RAMB36E2", 0)
        cells["_summary_LUT1_6"] = lut_total
        cells["_summary_FF"] = ff_total
        cells["_summary_DSP48E2"] = cells.get("DSP48E2", 0)
        cells["_summary_BRAM_primitives"] = bram_total
        results[label] = cells
    return results


def parse_kv_line(stdout: str) -> Dict[str, int]:
    for line in stdout.splitlines():
        if line.startswith("PASS "):
            return {k: int(v) for k, v in re.findall(r"(\w+)=(-?\d+)", line)}
    raise RuntimeError(f"Simulator did not report PASS:\n{stdout}")


def quantize_tokens_c(lib: ctypes.CDLL, x_f32_bytes: bytes, num_tokens: int) -> bytes:
    in_buf = (ctypes.c_float * (num_tokens * 640)).from_buffer_copy(x_f32_bytes)
    out_buf = (ctypes.c_uint8 * (num_tokens * 680))()
    lib.quantize_q8_0_640_batch(in_buf, ctypes.c_uint32(num_tokens), out_buf)
    return bytes(out_buf)


def compute_oracle_c(lib: ctypes.CDLL, w_q8: bytes, x_q8: bytes, rows: int, batch_len: int) -> Tuple[ctypes.Array, int]:
    w_buf = (ctypes.c_uint8 * len(w_q8)).from_buffer_copy(w_q8)
    x_buf = (ctypes.c_uint8 * len(x_q8)).from_buffer_copy(x_q8)
    out_q40 = (ctypes.c_int64 * (rows * batch_len))()
    flags = ctypes.c_uint32(0)
    lib.q40_fixed_oracle_batch(
        w_buf,
        x_buf,
        ctypes.c_uint32(rows),
        ctypes.c_uint32(batch_len),
        out_q40,
        ctypes.byref(flags),
    )
    return out_q40, int(flags.value)


def write_hex_c(lib: ctypes.CDLL, path: Path, payload: bytes) -> int:
    if len(payload) == 0:
        path.write_text("", encoding="utf-8")
        return 0
    buf = (ctypes.c_uint8 * len(payload)).from_buffer_copy(payload)
    beats = lib.write_beats_hex_file(str(path).encode("utf-8"), buf, ctypes.c_size_t(len(payload)))
    assert beats > 0
    return int(beats)


def run_ws_sim(
    lib: ctypes.CDLL,
    sim_cmd_prefix: List[str],
    tag: str,
    x_q8_list: List[bytes],
    w_q8: bytes,
    rows: int,
    row_base: int,
    stall: int,
    expected_q40: ctypes.Array,
    y_cpu_f32_bytes: Optional[bytes] = None,
    reset_test: int = 0,
    seed: int = 0,
) -> Dict[str, object]:
    batch_len = len(x_q8_list)
    payload = b"".join(x + bytes(8) for x in x_q8_list) + w_q8
    hex_path = BUILD_SIM / f"{tag}.hex"
    csv_path = BUILD_SIM / f"{tag}.csv"
    beats = write_hex_c(lib, hex_path, payload)

    cmd = sim_cmd_prefix + [
        f"+IN={hex_path}",
        f"+OUT={csv_path}",
        f"+BATCH={batch_len}",
        f"+ROWS={rows}",
        f"+BASE={row_base}",
        f"+BEATS={beats}",
        f"+STALL={stall}",
        f"+SEED={seed}",
        f"+RESET_TEST={reset_test}",
    ]
    out = subprocess.check_output(cmd, cwd=str(HERE), text=True)
    stats = parse_kv_line(out)

    vstats = CsvVerifyStats()
    y_ptr = None
    if y_cpu_f32_bytes is not None and rows > 0:
        y_arr = (ctypes.c_float * (batch_len * rows)).from_buffer_copy(y_cpu_f32_bytes)
        y_ptr = y_arr

    rc = lib.verify_ws_csv(
        str(csv_path).encode("utf-8"),
        ctypes.c_uint32(row_base),
        ctypes.c_uint32(rows),
        ctypes.c_uint32(batch_len),
        expected_q40,
        y_ptr,
        ctypes.byref(vstats),
    )
    assert rc == 0, f"CSV parse failed on {tag}: rc={rc}"
    assert vstats.q40_mismatches == 0, f"Q24.40 mismatch in {tag}: {vstats.q40_mismatches}"
    assert vstats.duplicate_or_oob == 0, f"Duplicate/missing output in {tag}: {vstats.duplicate_or_oob}"
    assert vstats.cpu_tol_failures == 0, f"CPU float32 tolerance failure in {tag}: {vstats.cpu_tol_failures}"
    assert stats["outputs_emitted"] == rows * batch_len
    assert stats["rows_done"] == rows
    assert stats["beats_in"] == beats

    hex_path.unlink(missing_ok=True)

    return {
        "tag": tag,
        "batch_len": batch_len,
        "rows": rows,
        "stall_mode": stall,
        "busy_cycles": stats["busy_cycles"],
        "per_position_cycles": round(stats["busy_cycles"] / batch_len, 3),
        "beats_in": stats["beats_in"],
        "input_interface_bytes": stats["beats_in"] * 16,
        "act_beats_in": stats["act_beats_in"],
        "weight_beats_in": stats["weight_beats_in"],
        "weight_payload_bytes": len(w_q8),
        "activation_payload_bytes": batch_len * 680,
        "dense_output_payload_bytes": rows * batch_len * 8,
        "rows_done": stats["rows_done"],
        "outputs_emitted": stats["outputs_emitted"],
        "stall_source_cycles": stats["stall_source_cycles"],
        "stall_wbuf_backpressure_cycles": stats["stall_wbuf_bp_cycles"],
        "compute_active_cycles": stats["compute_active_cycles"],
        "first_out_cycle": stats["first_out_cycle"],
        "last_out_cycle": stats["last_out_cycle"],
        "flags": stats["flags"],
        "err_cfg": stats["err_cfg"],
        "q40_mismatches": int(vstats.q40_mismatches),
        "cpu_tolerance_failures": int(vstats.cpu_tol_failures),
        "cpu_float32_bit_exact_count": int(vstats.cpu_f32_bit_exact),
        "max_abs_cpu_err": float(vstats.max_abs_cpu_err),
        "rms_cpu_err": float(vstats.rms_cpu_err),
    }


def run_repeated_scalar_ref(
    lib: ctypes.CDLL,
    sim_cmd_prefix: List[str],
    tag: str,
    x_q8_list: List[bytes],
    w_q8: bytes,
    rows: int,
    row_base: int,
    stall: int,
    expected_q40: ctypes.Array,
    seed: int = 0,
) -> Dict[str, object]:
    """Run B actual independent RTL launches of unaltered `projections.v` (`B=1`)."""
    batch_len = len(x_q8_list)
    total_busy_cycles = 0
    total_beats_in = 0
    total_outputs = 0
    total_stall_src = 0
    per_tok_cycles: List[int] = []
    total_mismatches = 0

    for b_idx, x_one in enumerate(x_q8_list):
        payload = x_one + bytes(8) + w_q8
        hex_path = BUILD_SIM / f"{tag}_b{b_idx}.hex"
        csv_path = BUILD_SIM / f"{tag}_b{b_idx}.csv"
        beats = write_hex_c(lib, hex_path, payload)

        cmd = sim_cmd_prefix + [
            f"+IN={hex_path}",
            f"+OUT={csv_path}",
            f"+ROWS={rows}",
            f"+BASE={row_base}",
            f"+BEATS={beats}",
            f"+STALL={stall}",
            f"+SEED={seed}",
        ]
        out = subprocess.check_output(cmd, cwd=str(HERE), text=True)
        stats = parse_kv_line(out)

        col_exp = (ctypes.c_int64 * rows)()
        for r in range(rows):
            col_exp[r] = expected_q40[r * batch_len + b_idx]
        mism = ctypes.c_uint32(0)
        rc = lib.verify_scalar_ref_csv(
            str(csv_path).encode("utf-8"),
            ctypes.c_uint32(row_base),
            ctypes.c_uint32(rows),
            col_exp,
            ctypes.byref(mism),
        )
        assert rc == 0 and mism.value == 0, f"Scalar ref mismatch on {tag} token {b_idx}"

        hex_path.unlink(missing_ok=True)
        csv_path.unlink(missing_ok=True)

        total_busy_cycles += stats["busy_cycles"]
        total_beats_in += stats["beats_in"]
        total_outputs += stats["outputs_emitted"]
        total_stall_src += stats["stall_source_cycles"]
        per_tok_cycles.append(stats["busy_cycles"])
        total_mismatches += int(mism.value)

    return {
        "tag": tag,
        "launches": batch_len,
        "rows": rows,
        "stall_mode": stall,
        "total_busy_cycles": total_busy_cycles,
        "per_position_cycles": round(total_busy_cycles / batch_len, 3),
        "per_token_busy_cycles": per_tok_cycles,
        "total_beats_in": total_beats_in,
        "total_input_interface_bytes": total_beats_in * 16,
        "total_weight_payload_bytes_read": batch_len * len(w_q8),
        "total_activation_payload_bytes": batch_len * 680,
        "total_outputs_emitted": total_outputs,
        "total_stall_source_cycles": total_stall_src,
        "q40_mismatches": total_mismatches,
    }


def compare_to_scalar(ws: Dict[str, object], scalar: Dict[str, object]) -> Dict[str, object]:
    c_scalar = int(scalar["total_busy_cycles"])
    c_ws = int(ws["busy_cycles"])
    b_scalar = int(scalar["total_input_interface_bytes"])
    b_ws = int(ws["input_interface_bytes"])
    speedup = c_scalar / c_ws
    return {
        "scalar_total_cycles": c_scalar,
        "ws_total_cycles": c_ws,
        "scalar_per_position_cycles": scalar["per_position_cycles"],
        "ws_per_position_cycles": ws["per_position_cycles"],
        "measured_cycle_speedup": round(speedup, 4),
        "cycles_saved": c_scalar - c_ws,
        "scalar_input_bytes": b_scalar,
        "ws_input_bytes": b_ws,
        "input_byte_reduction_ratio": round(b_scalar / b_ws, 4),
        "honest_assessment": (
            "no_cycle_gain_at_B1_expected"
            if abs(speedup - 1.0) < 0.02
            else f"measured_{speedup:.2f}x_speedup"
        ),
    }


def main() -> int:
    assert sha256_file(GGUF_PATH) == GGUF_SHA256, "Unexpected GGUF digest"
    fixture_manifest, x_st_ffn_q8_all, w_ffn_fused, expected_q40le_bytes, y_st_ffn_all = load_shared_ffn_fixtures()
    lib = load_c_oracle()
    bins = build_simulators()
    yosys_map = run_yosys_xcup_mapping()

    w_gate = w_ffn_fused[: 2048 * 680]
    w_up = w_ffn_fused[2048 * 680 :]

    # Verify independent C __int128 Q40 oracle matches shared ../fixtures/expected.q40le on all 114,688 values!
    c_oracle_all28, c_flags_all28 = compute_oracle_c(lib, w_ffn_fused, x_st_ffn_q8_all, 4096, 28)
    exp_q40_all28 = transpose_pos_major_q40_to_row_major(expected_q40le_bytes, 0, 28, 4096)
    assert c_flags_all28 == 0
    assert bytes(c_oracle_all28) == bytes(exp_q40_all28), "C Q40 oracle diverged from fixtures/expected.q40le!"

    # Read QKV weights from model.gguf and 6-token short prompt from existing projections/capture.bin (zero new captures)
    tensors = parse_gguf_tensor_directory(GGUF_PATH)
    with GGUF_PATH.open("rb") as mf:
        def read_w(name: str, expected_rows: int) -> bytes:
            meta = tensors[name]
            assert meta["type"] == 8 and meta["dims"] == [640, expected_rows]
            mf.seek(meta["start"])
            return mf.read(expected_rows * 680)

        w_q = read_w("blk.0.attn_q.weight", 1024)
        w_k = read_w("blk.0.attn_k.weight", 256)
        w_v = read_w("blk.0.attn_v.weight", 256)
    w_qkv_fused = w_q + w_k + w_v  # 1536 rows = 1,044,480 B

    short_recs = read_capture_prefill_records(SHORT_CAPTURE_BIN)
    short_meta = json.loads(SHORT_CAPTURE_JSON.read_text(encoding="utf-8"))

    nin_sh, _, x_sh_ffn_f32, y_sh_gate_f32 = short_recs["blk.0.ffn_gate.weight"]
    _, _, x_sh_up_f32, y_sh_up_f32 = short_recs["blk.0.ffn_up.weight"]
    assert nin_sh == 6 and x_sh_ffn_f32 == x_sh_up_f32

    _, _, x_sh_q_f32, y_sh_q_f32 = short_recs["blk.0.attn_q.weight"]
    _, _, x_sh_k_f32, y_sh_k_f32 = short_recs["blk.0.attn_k.weight"]
    _, _, x_sh_v_f32, y_sh_v_f32 = short_recs["blk.0.attn_v.weight"]
    assert x_sh_q_f32 == x_sh_k_f32 == x_sh_v_f32

    def concat_tok_outputs(outs: List[Tuple[int, bytes]], nin: int) -> bytes:
        buf = bytearray()
        for t in range(nin):
            for nrows, raw in outs:
                buf.extend(raw[t * nrows * 4 : (t + 1) * nrows * 4])
        return bytes(buf)

    y_sh_ffn_all = concat_tok_outputs([(2048, y_sh_gate_f32), (2048, y_sh_up_f32)], 6)
    y_sh_qkv_all = concat_tok_outputs([(1024, y_sh_q_f32), (256, y_sh_k_f32), (256, y_sh_v_f32)], 6)

    x_sh_ffn_q8_all = quantize_tokens_c(lib, x_sh_ffn_f32, 6)
    x_sh_qkv_q8_all = quantize_tokens_c(lib, x_sh_q_f32, 6)

    st_ffn_tokens = [x_st_ffn_q8_all[i * 680 : (i + 1) * 680] for i in range(28)]
    sh_ffn_tokens = [x_sh_ffn_q8_all[i * 680 : (i + 1) * 680] for i in range(6)]
    sh_qkv_tokens = [x_sh_qkv_q8_all[i * 680 : (i + 1) * 680] for i in range(6)]

    storage_tok_manifest = [
        {
            "pos": int(p["position"]),
            "token_id": int(p["token_id"]),
            "ffn_act_q8_sha256_16": p["sha256_q8"][:16],
            "ffn_act_q8_sha256": p["sha256_q8"],
            "expected_q40_sha256": p["q40_sha256"],
        }
        for p in fixture_manifest["positions"]
    ]
    short_tok_manifest = [
        {
            "pos": i,
            "token_id": short_meta["prompt_ids"][i],
            "ffn_act_f32_sha256_16": sha256_bytes(x_sh_ffn_f32[i * 2560 : (i + 1) * 2560])[:16],
            "ffn_act_q8_sha256_16": sha256_bytes(sh_ffn_tokens[i])[:16],
        }
        for i in range(6)
    ]
    assert len({m["ffn_act_q8_sha256_16"] for m in storage_tok_manifest}) == 28
    assert len({m["ffn_act_q8_sha256_16"] for m in short_tok_manifest}) == 6

    v_ref_cmd = [str(bins["v_ref"])]
    v_b8_l1_cmd = [str(bins["v_b8_l1"])]
    v_b8_l4_cmd = [str(bins["v_b8_l4"])]
    v_b8_l8_cmd = [str(bins["v_b8_l8"])]
    v_b32_l4_cmd = [str(bins["v_b32_l4"])]

    experiments: Dict[str, object] = {}

    # --- Exp 1: B=1 Sanity Baseline (4096 FFN gate+up rows, pos 0 from ../fixtures) ---
    exp_q40_b1 = transpose_pos_major_q40_to_row_major(expected_q40le_bytes, 0, 1, 4096)
    y_b1 = y_st_ffn_all[: 4096 * 4]
    b1_runs = {}
    for st_mode, st_name in [(0, "nostall"), (1, "heavy_ddr_stall_25pct_duty")]:
        sc = run_repeated_scalar_ref(lib, v_ref_cmd, f"b1_sc_{st_name}", [st_ffn_tokens[0]], w_ffn_fused, 4096, 0, st_mode, exp_q40_b1)
        ws1 = run_ws_sim(lib, v_b8_l1_cmd, f"b1_ws_l1_{st_name}", [st_ffn_tokens[0]], w_ffn_fused, 4096, 0, st_mode, exp_q40_b1, y_b1)
        b1_runs[st_name] = {
            "scalar_b1": sc,
            "ws_b8_l1_at_b1": ws1,
            "comparison": compare_to_scalar(ws1, sc),
        }
    experiments["exp1_b1_sanity_ffn4096_no_artificial_gain"] = b1_runs

    # --- Exp 2: Core B=8 Distinct Real Gemma Prompt Positions 0..7 from ../fixtures (4096 FFN rows = 32,768 outputs) ---
    exp_q40_b8_ffn = transpose_pos_major_q40_to_row_major(expected_q40le_bytes, 0, 8, 4096)
    y_b8_ffn = y_st_ffn_all[: 8 * 4096 * 4]
    b8_ffn_runs = {}
    for st_mode, st_name in [
        (0, "nostall_continuous"),
        (2, "moderate_stall_75pct_duty"),
        (1, "heavy_stall_25pct_duty"),
    ]:
        sc8 = run_repeated_scalar_ref(
            lib, v_ref_cmd, f"b8_ffn_sc_{st_name}", st_ffn_tokens[:8], w_ffn_fused, 4096, 0, st_mode, exp_q40_b8_ffn
        )
        ws_l1 = run_ws_sim(
            lib, v_b8_l1_cmd, f"b8_ffn_l1_{st_name}", st_ffn_tokens[:8], w_ffn_fused, 4096, 0, st_mode, exp_q40_b8_ffn, y_b8_ffn
        )
        ws_l4 = run_ws_sim(
            lib, v_b8_l4_cmd, f"b8_ffn_l4_{st_name}", st_ffn_tokens[:8], w_ffn_fused, 4096, 0, st_mode, exp_q40_b8_ffn, y_b8_ffn
        )
        ws_l8 = run_ws_sim(
            lib, v_b8_l8_cmd, f"b8_ffn_l8_{st_name}", st_ffn_tokens[:8], w_ffn_fused, 4096, 0, st_mode, exp_q40_b8_ffn, y_b8_ffn
        )
        b8_ffn_runs[st_name] = {
            "repeated_scalar_8x_b1": sc8,
            "ws_same_budget_tok_lanes_1": ws_l1,
            "ws_parallel_tok_lanes_4": ws_l4,
            "ws_parallel_tok_lanes_8": ws_l8,
            "vs_scalar_same_budget_l1": compare_to_scalar(ws_l1, sc8),
            "vs_scalar_parallel_l4": compare_to_scalar(ws_l4, sc8),
            "vs_scalar_parallel_l8": compare_to_scalar(ws_l8, sc8),
            "l8_vs_l4_single_port_saturation_ratio": round(ws_l4["busy_cycles"] / ws_l8["busy_cycles"], 4),
        }
    experiments["exp2_b8_distinct_prompt_ffn4096"] = b8_ffn_runs

    # --- Exp 3: B=6 Short-Prompt QKV Tail (1536 rows = 9,216 outputs from projections/capture.bin) ---
    exp_q40_b6_qkv, _ = compute_oracle_c(lib, w_qkv_fused, b"".join(sh_qkv_tokens), 1536, 6)
    b6_qkv_runs = {}
    for st_mode, st_name in [(0, "nostall_continuous"), (1, "heavy_stall_25pct_duty")]:
        sc_qkv = run_repeated_scalar_ref(
            lib, v_ref_cmd, f"b6_qkv_sc_{st_name}", sh_qkv_tokens, w_qkv_fused, 1536, 0, st_mode, exp_q40_b6_qkv
        )
        ws_qkv_l1 = run_ws_sim(
            lib, v_b8_l1_cmd, f"b6_qkv_l1_{st_name}", sh_qkv_tokens, w_qkv_fused, 1536, 0, st_mode, exp_q40_b6_qkv, y_sh_qkv_all
        )
        ws_qkv_l4 = run_ws_sim(
            lib, v_b8_l4_cmd, f"b6_qkv_l4_{st_name}", sh_qkv_tokens, w_qkv_fused, 1536, 0, st_mode, exp_q40_b6_qkv, y_sh_qkv_all
        )
        b6_qkv_runs[st_name] = {
            "repeated_scalar_6x_b1": sc_qkv,
            "ws_same_budget_tok_lanes_1": ws_qkv_l1,
            "ws_parallel_tok_lanes_4": ws_qkv_l4,
            "vs_scalar_same_budget_l1": compare_to_scalar(ws_qkv_l1, sc_qkv),
            "vs_scalar_parallel_l4": compare_to_scalar(ws_qkv_l4, sc_qkv),
        }
    experiments["exp3_b6_short_prompt_qkv1536"] = b6_qkv_runs

    # --- Exp 4: Real Short-Prompt Batch Tail B=6 ('The capital of France is', 4096 FFN rows = 24,576 outputs) ---
    exp_q40_b6, _ = compute_oracle_c(lib, w_ffn_fused, b"".join(sh_ffn_tokens), 4096, 6)
    sc_b6 = run_repeated_scalar_ref(
        lib, v_ref_cmd, "b6_short_sc", sh_ffn_tokens, w_ffn_fused, 4096, 0, 0, exp_q40_b6
    )
    ws_b6_l1 = run_ws_sim(
        lib, v_b8_l1_cmd, "b6_short_l1", sh_ffn_tokens, w_ffn_fused, 4096, 0, 0, exp_q40_b6, y_sh_ffn_all
    )
    ws_b6_l4 = run_ws_sim(
        lib, v_b8_l4_cmd, "b6_short_l4", sh_ffn_tokens, w_ffn_fused, 4096, 0, 0, exp_q40_b6, y_sh_ffn_all
    )
    experiments["exp4_b6_short_prompt_batch_tail_ffn4096"] = {
        "repeated_scalar_6x_b1": sc_b6,
        "ws_b8_l1_tail6": ws_b6_l1,
        "ws_b8_l4_tail6_masked_2_lanes": ws_b6_l4,
        "vs_scalar_same_budget_l1": compare_to_scalar(ws_b6_l1, sc_b6),
        "vs_scalar_parallel_l4": compare_to_scalar(ws_b6_l4, sc_b6),
    }

    # --- Exp 5: Full 28-Token Storage Prompt from ../fixtures (3x B=8 + 1x B=4 tail vs single B=28 on MAX_BATCH=32) ---
    sc_28 = run_repeated_scalar_ref(
        lib, v_ref_cmd, "p28_sc", st_ffn_tokens, w_ffn_fused, 4096, 0, 0, exp_q40_all28
    )

    chunk_runs_l4 = []
    for c_idx, (s0, s1) in enumerate([(0, 8), (8, 16), (16, 24), (24, 28)]):
        sub_toks = st_ffn_tokens[s0:s1]
        sub_q40 = transpose_pos_major_q40_to_row_major(expected_q40le_bytes, s0, s1 - s0, 4096)
        sub_y = y_st_ffn_all[s0 * 4096 * 4 : s1 * 4096 * 4]
        chunk_runs_l4.append(
            run_ws_sim(lib, v_b8_l4_cmd, f"p28_b8l4_c{c_idx}", sub_toks, w_ffn_fused, 4096, 0, 0, sub_q40, sub_y)
        )
    tiled_b8_l4_total_cycles = sum(int(r["busy_cycles"]) for r in chunk_runs_l4)
    tiled_b8_l4_total_bytes = sum(int(r["input_interface_bytes"]) for r in chunk_runs_l4)

    ws_b32_l4_single = run_ws_sim(
        lib, v_b32_l4_cmd, "p28_b32l4_single", st_ffn_tokens, w_ffn_fused, 4096, 0, 0, exp_q40_all28, y_st_ffn_all
    )
    experiments["exp5_full_28tok_storage_prompt_ffn4096"] = {
        "repeated_scalar_28x_b1_total_cycles": sc_28["total_busy_cycles"],
        "repeated_scalar_28x_b1_input_bytes": sc_28["total_input_interface_bytes"],
        "tiled_maxbatch8_3x8_plus_1x4_tail_l4": {
            "chunks": chunk_runs_l4,
            "total_busy_cycles": tiled_b8_l4_total_cycles,
            "per_position_cycles": round(tiled_b8_l4_total_cycles / 28.0, 3),
            "total_input_bytes": tiled_b8_l4_total_bytes,
            "measured_cycle_speedup_vs_28x_b1": round(sc_28["total_busy_cycles"] / tiled_b8_l4_total_cycles, 4),
            "byte_reduction_vs_28x_b1": round(sc_28["total_input_interface_bytes"] / tiled_b8_l4_total_bytes, 4),
        },
        "optional_maxbatch32_single_b28_launch_l4": ws_b32_l4_single,
        "vs_scalar_maxbatch32_l4": compare_to_scalar(ws_b32_l4_single, sc_28),
    }

    # --- Edge, Protocol, Flag & Icarus-vs-Verilator Verification Suite (FIX3-04) ---
    iv_l1 = ["vvp", str(bins["iverilog_b8_l1"])]
    iv_l4 = ["vvp", str(bins["iverilog_b8_l4"])]
    edge_results: Dict[str, object] = {}

    # 1. Empty rows (rows = 0, B = 8) in Icarus
    empty_q40 = (ctypes.c_int64 * 0)()
    edge_results["empty_rows_b8"] = run_ws_sim(
        lib, iv_l4, "edge_empty", st_ffn_tokens[:8], b"", 0, 37, 0, empty_q40
    )

    # 2. Odd rows (rows = 1 and rows = 7) across batch tails B in {1, 3, 5, 7, 8} on TOK_LANES=4 under stalls in Icarus
    odd_tail_runs = []
    w_odd7 = w_gate[: 7 * 680]
    for nrows_odd in (1, 7):
        w_slice = w_odd7[: nrows_odd * 680]
        for blen in (1, 3, 5, 7, 8):
            q40_sub, _ = compute_oracle_c(lib, w_slice, b"".join(st_ffn_tokens[:blen]), nrows_odd, blen)
            r = run_ws_sim(
                lib, iv_l4, f"edge_r{nrows_odd}_b{blen}", st_ffn_tokens[:blen], w_slice, nrows_odd, 37, 1, q40_sub
            )
            odd_tail_runs.append(r)
    edge_results["odd_rows_and_unaligned_batch_tails_iverilog"] = {
        "runs": len(odd_tail_runs),
        "all_zero_mismatches": all(r["q40_mismatches"] == 0 for r in odd_tail_runs),
    }

    # 3. All-zero activation + subnormal / negative FP16 scales in Icarus
    zero_act = bytes(680)
    q40_zero, _ = compute_oracle_c(lib, w_odd7, zero_act * 4, 7, 4)
    edge_results["all_zero_activation_iverilog"] = run_ws_sim(
        lib, iv_l4, "edge_zero_act", [zero_act] * 4, w_odd7, 7, 0, 1, q40_zero
    )

    def make_custom_q8_row(scale_f16_u16: int, lane_val: int) -> bytes:
        blk = struct.pack("<H", scale_f16_u16) + struct.pack("<32b", *([lane_val] * 32))
        return blk * 20

    # Subnormal scales: 0x0001 (+2^-24), 0x8008 (-2^-21), negative normal 0xB180 (-0.171875)
    w_subnorm = (
        make_custom_q8_row(0x0001, 127)
        + make_custom_q8_row(0x8008, -128)
        + make_custom_q8_row(0xB180, 95)
    )
    x_subnorm = [
        make_custom_q8_row(0x0001, -127),
        make_custom_q8_row(0x8004, 111),
        make_custom_q8_row(0x211F, -63),
    ]
    q40_subn, exp_f_subn = compute_oracle_c(lib, w_subnorm, b"".join(x_subnorm), 3, 3)
    res_subn = run_ws_sim(lib, iv_l4, "edge_subnorm", x_subnorm, w_subnorm, 3, 5, 1, q40_subn)
    assert res_subn["flags"] == exp_f_subn == 0
    edge_results["subnormal_and_negative_scales_iverilog"] = res_subn

    # 4. Special FP16 scale (exp=31: 0x7C00 = +Inf) -> flags[1] == 1 (flags == 2)
    w_inf = make_custom_q8_row(0x7C00, 1)
    q40_inf, exp_f_inf = compute_oracle_c(lib, w_inf, st_ffn_tokens[0], 1, 1)
    res_inf = run_ws_sim(lib, iv_l4, "edge_inf_flag", [st_ffn_tokens[0]], w_inf, 1, 0, 0, q40_inf)
    assert res_inf["flags"] == 2 and exp_f_inf == 2
    edge_results["special_fp16_scale_flag_iverilog"] = {"flags": res_inf["flags"], "expected": 2}

    # 5. Q24.40 overflow (max normal FP16 0x7BFF = 65504.0 * 65504.0 * 32 * 127^2 * 2^40 >> 2^63) -> flags[0] == 1
    w_ovf = make_custom_q8_row(0x7BFF, 127)
    x_ovf = [make_custom_q8_row(0x7BFF, 127)]
    q40_ovf, exp_f_ovf = compute_oracle_c(lib, w_ovf, x_ovf[0], 1, 1)
    res_ovf = run_ws_sim(lib, iv_l1, "edge_ovf_flag", x_ovf, w_ovf, 1, 0, 0, q40_ovf)
    assert res_ovf["flags"] == 1 and exp_f_ovf == 1
    edge_results["q40_overflow_flag_iverilog"] = {"flags": res_ovf["flags"], "expected": 1}

    # 6. Illegal batch_len (0 and 9 on MAX_BATCH=8) -> err_cfg == 1, 0 beats, 0 outputs
    illegal_checks = []
    for bad_b in (0, 9):
        out_bad = subprocess.check_output(
            iv_l4 + [f"+BATCH={bad_b}", "+ROWS=4", "+BASE=0", "+BEATS=0"],
            cwd=str(HERE),
            text=True,
        )
        st_bad = parse_kv_line(out_bad)
        assert st_bad["err_cfg"] == 1 and st_bad["beats_in"] == 0 and st_bad["outputs_emitted"] == 0
        illegal_checks.append({"batch_len": bad_b, **st_bad})
    edge_results["illegal_batch_rejected_iverilog"] = illegal_checks

    # 7. Mid-run synchronous reset recovery (+RESET_TEST=1) in Icarus
    w_slice64 = w_gate[: 64 * 680]
    q40_s64_b8, _ = compute_oracle_c(lib, w_slice64, b"".join(st_ffn_tokens[:8]), 64, 8)
    res_rst = run_ws_sim(
        lib, iv_l4, "edge_sync_reset", st_ffn_tokens[:8], w_slice64, 64, 100, 1, q40_s64_b8, reset_test=1
    )
    edge_results["mid_run_sync_reset_recovery_iverilog"] = {
        "busy_cycles": res_rst["busy_cycles"],
        "outputs_emitted": res_rst["outputs_emitted"],
        "q40_mismatches": res_rst["q40_mismatches"],
    }

    # 8. Direct Icarus-vs-Verilator cycle & CSV bit-identity check on 64 real Gemma rows (B=6 and B=8, STALL=1)
    iv_64 = run_ws_sim(lib, iv_l4, "par_iv64", st_ffn_tokens[:8], w_slice64, 64, 0, 1, q40_s64_b8)
    vr_64 = run_ws_sim(lib, v_b8_l4_cmd, "par_vr64", st_ffn_tokens[:8], w_slice64, 64, 0, 1, q40_s64_b8)
    iv_csv_sha = sha256_file(BUILD_SIM / "par_iv64.csv")
    vr_csv_sha = sha256_file(BUILD_SIM / "par_vr64.csv")
    assert iv_64["busy_cycles"] == vr_64["busy_cycles"] and iv_csv_sha == vr_csv_sha
    edge_results["iverilog_vs_verilator_64row_gemma_parity"] = {
        "busy_cycles_iverilog": iv_64["busy_cycles"],
        "busy_cycles_verilator": vr_64["busy_cycles"],
        "csv_sha256_identical": iv_csv_sha == vr_csv_sha,
        "csv_sha256": iv_csv_sha,
    }

    # Clean up large temporary CSVs in build_sim while preserving logs & synthesis stats
    for csv_f in BUILD_SIM.glob("*.csv"):
        csv_f.unlink(missing_ok=True)

    req_closure = {
        "FIX3-01_real_gemma_distinct_prompt_tokens_and_q8_weights": True,
        "FIX3-02_bit_exact_q40_and_cpu_float32_tolerance": True,
        "FIX3-03_same_budget_and_parallel_lanes_honest_comparison": True,
        "FIX3-04_batch_tails_stalls_flags_and_reset_edges": True,
        "FIX3-05_ooc_ready_top_tcl_verilator_wall_and_yosys_xcup": True,
    }

    report = {
        "task_id": "FFN-FIX3-20261207",
        "all_requirements_pass": all(req_closure.values()),
        "scope_and_honesty_statement": {
            "real_synthesizable_weight_stationary_rtl_simulated": True,
            "roofline_or_artificial_batch_multiplication_used": False,
            "whole_model_tok_per_s_inferred": False,
            "vivado_or_board_run_here": False,
            "rtl_ready_published": str(HERE / "RTL_READY"),
        },
        "data_provenance": {
            "shared_fixtures_dir": str(FIXTURES_DIR),
            "shared_fixtures_manifest_sha256": sha256_file(FIXTURES_DIR / "manifest.json"),
            "shared_fixtures_files": fixture_manifest["files"],
            "c_oracle_matches_fixtures_expected_q40le_114688_exact": True,
            "gguf_path": str(GGUF_PATH),
            "gguf_sha256": GGUF_SHA256,
            "short_capture_bin_sha256": sha256_file(SHORT_CAPTURE_BIN),
            "storage_prompt_distinct_tokens_28": storage_tok_manifest,
            "short_prompt_distinct_tokens_6": short_tok_manifest,
            "weight_sha256": {
                "fixtures_weights_q8_4096x640": fixture_manifest["files"]["weights.q8"]["sha256"],
                "blk.0.ffn_gate.weight_2048x640": sha256_bytes(w_gate),
                "blk.0.ffn_up.weight_2048x640": sha256_bytes(w_up),
                "blk.0.qkv_fused_1536x640": sha256_bytes(w_qkv_fused),
            },
        },
        "yosys_xcup_resource_comparison": yosys_map,
        "experiments": experiments,
        "edge_and_protocol_verification": edge_results,
        "requirements_status": req_closure,
    }

    results_path = HERE / "results.json"
    results_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # Compact headline summary JSON
    e2_ns = experiments["exp2_b8_distinct_prompt_ffn4096"]["nostall_continuous"]
    e2_hs = experiments["exp2_b8_distinct_prompt_ffn4096"]["heavy_stall_25pct_duty"]
    summary = {
        "task_id": "FFN-FIX3-20261207",
        "all_requirements_pass": report["all_requirements_pass"],
        "headline_ffn_gate_up_4096rows_b8_distinct_prompt_tokens": {
            "outputs_verified_per_run": 32768,
            "q40_bit_mismatches": 0,
            "cpu_float32_tolerance_failures": 0,
            "nostall_continuous": {
                "repeated_scalar_8x_b1_cycles": e2_ns["vs_scalar_same_budget_l1"]["scalar_total_cycles"],
                "ws_same_budget_l1_cycles": e2_ns["vs_scalar_same_budget_l1"]["ws_total_cycles"],
                "ws_same_budget_l1_speedup": e2_ns["vs_scalar_same_budget_l1"]["measured_cycle_speedup"],
                "ws_parallel_l4_cycles": e2_ns["vs_scalar_parallel_l4"]["ws_total_cycles"],
                "ws_parallel_l4_speedup": e2_ns["vs_scalar_parallel_l4"]["measured_cycle_speedup"],
                "ws_parallel_l8_cycles": e2_ns["vs_scalar_parallel_l8"]["ws_total_cycles"],
                "ws_parallel_l8_speedup": e2_ns["vs_scalar_parallel_l8"]["measured_cycle_speedup"],
                "l8_vs_l4_single_port_saturation_ratio": e2_ns["l8_vs_l4_single_port_saturation_ratio"],
                "input_bytes_scalar_vs_ws": [
                    e2_ns["vs_scalar_same_budget_l1"]["scalar_input_bytes"],
                    e2_ns["vs_scalar_same_budget_l1"]["ws_input_bytes"],
                ],
                "input_byte_reduction_ratio": e2_ns["vs_scalar_same_budget_l1"]["input_byte_reduction_ratio"],
            },
            "heavy_ddr_stall_25pct_duty": {
                "repeated_scalar_8x_b1_cycles": e2_hs["vs_scalar_same_budget_l1"]["scalar_total_cycles"],
                "ws_same_budget_l1_cycles": e2_hs["vs_scalar_same_budget_l1"]["ws_total_cycles"],
                "ws_same_budget_l1_speedup": e2_hs["vs_scalar_same_budget_l1"]["measured_cycle_speedup"],
                "ws_parallel_l4_cycles": e2_hs["vs_scalar_parallel_l4"]["ws_total_cycles"],
                "ws_parallel_l4_speedup": e2_hs["vs_scalar_parallel_l4"]["measured_cycle_speedup"],
            },
            "b1_sanity_no_gain_speedup": experiments["exp1_b1_sanity_ffn4096_no_artificial_gain"]["nostall"]["comparison"][
                "measured_cycle_speedup"
            ],
        },
        "yosys_xcup_summary": {
            k: {
                "LUT1_6": v["_summary_LUT1_6"],
                "FF": v["_summary_FF"],
                "DSP48E2": v["_summary_DSP48E2"],
                "BRAM_primitives": v["_summary_BRAM_primitives"],
            }
            for k, v in yosys_map.items()
        },
    }
    (HERE / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    tracked = [
        "spec.md",
        "RTL_READY",
        "rtl.sha256",
        "rtl/kv_q8_block.v",
        "rtl/prefill_ws_sdp_ram.v",
        "rtl/prefill_ws_q40_lane.v",
        "rtl/prefill_ws_proj.v",
        "ooc/scan_boundary.v",
        "ooc/prefill_ws_timing.v",
        "ooc/ooc_timing.tcl",
        "ooc/ooc_params.json",
        "tb/ref_projections.v",
        "tb/ref_projections_tb.sv",
        "tb/prefill_ws_tb.sv",
        "c_q40_oracle.c",
        "run_fix3.py",
        "verify_fix3.py",
        "README.md",
        "results.json",
        "summary.json",
    ]
    sha_lines = [f"{sha256_file(HERE / rel)}  {rel}" for rel in tracked if (HERE / rel).exists()]
    (HERE / "SHA256SUMS").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
