"""Independent Dense Reference for 4Q / 1KV Scaled Dot-Product Attention.

Provides:
  1. Pure-Python stdlib FP64 golden reference (zero C / third-party deps) for
     cross-verifying the compiled C99 '-ffp-contract=off' reference kernel.
  2. Exhaustive 65,536-codepoint IEEE-754 binary16 decoder verification.
  3. ctypes wrapper around c_dense_ref.c (FP64 golden + two-pass dense FP32).
"""

from __future__ import annotations

import array
import ctypes
import math
import os
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

HERE = Path(__file__).resolve().parent
BUILD_LIB_DIR = HERE / "build_lib"


class _CDenseRefStats(ctypes.Structure):
    _fields_ = [
        ("min_logit", ctypes.c_double),
        ("max_logit", ctypes.c_double),
        ("start_tok", ctypes.c_uint32),
        ("valid_kv_tokens", ctypes.c_uint32),
        ("naive_fp32_overflow_heads", ctypes.c_uint32),
    ]


@dataclass(frozen=True)
class DenseRefResult:
    out_fp64: List[float]
    out_fp32_twopass: List[float]
    min_logit: float
    max_logit: float
    start_tok: int
    valid_kv_tokens: int
    naive_fp32_overflow_heads: int


_LIB_CACHE = None


def load_dense_ref_lib() -> ctypes.CDLL:
    global _LIB_CACHE
    if _LIB_CACHE is not None:
        return _LIB_CACHE

    BUILD_LIB_DIR.mkdir(parents=True, exist_ok=True)
    c_src = HERE / "c_dense_ref.c"
    so_path = BUILD_LIB_DIR / "libc_dense_ref.dylib"
    if (not so_path.exists()) or (c_src.stat().st_mtime > so_path.stat().st_mtime):
        cmd = [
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
        ]
        subprocess.run(cmd, check=True)

    lib = ctypes.CDLL(str(so_path))
    lib.ref_fp16_to_f32_bits_export.argtypes = [ctypes.c_uint16]
    lib.ref_fp16_to_f32_bits_export.restype = ctypes.c_uint32

    lib.dense_attention_reference.argtypes = [
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint16),
        ctypes.POINTER(ctypes.c_uint16),
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(_CDenseRefStats),
    ]
    lib.dense_attention_reference.restype = ctypes.c_int
    _LIB_CACHE = lib
    return lib


def verify_fp16_codec_exhaustive() -> dict:
    """Verify all 65,536 IEEE-754 binary16 bit patterns against Python struct '<e'."""
    lib = load_dense_ref_lib()
    finite_checked = 0
    inf_checked = 0
    nan_checked = 0
    mismatches = 0

    for h in range(65536):
        c_bits = lib.ref_fp16_to_f32_bits_export(h)
        py_val = struct.unpack("<e", struct.pack("<H", h))[0]
        if math.isnan(py_val):
            nan_checked += 1
            c_val = struct.unpack("<f", struct.pack("<I", c_bits))[0]
            if not math.isnan(c_val):
                mismatches += 1
        else:
            py_bits = struct.unpack("<I", struct.pack("<f", py_val))[0]
            if c_bits != py_bits:
                mismatches += 1
            if math.isinf(py_val):
                inf_checked += 1
            else:
                finite_checked += 1

    return {
        "codepoints_tested": 65536,
        "finite_exact_matches": finite_checked,
        "inf_exact_matches": inf_checked,
        "nan_matches": nan_checked,
        "mismatches": mismatches,
        "pass": mismatches == 0,
    }


def run_dense_reference(
    q_f32: array.array,
    k_fp16: array.array,
    v_fp16: array.array,
    seq_len: int,
    local_mode: bool,
) -> DenseRefResult:
    """Run independent dense FP64 golden and two-pass dense FP32 reference."""
    lib = load_dense_ref_lib()
    n_out = 4 * 256
    q_buf = (ctypes.c_float * n_out).from_buffer_copy(q_f32.tobytes())
    k_buf = (ctypes.c_uint16 * (seq_len * 256)).from_buffer_copy(k_fp16.tobytes())
    v_buf = (ctypes.c_uint16 * (seq_len * 256)).from_buffer_copy(v_fp16.tobytes())

    out64 = (ctypes.c_double * n_out)()
    out32 = (ctypes.c_float * n_out)()
    stats = _CDenseRefStats()

    rc = lib.dense_attention_reference(
        q_buf,
        k_buf,
        v_buf,
        ctypes.c_uint32(seq_len),
        ctypes.c_uint32(1 if local_mode else 0),
        out64,
        out32,
        ctypes.byref(stats),
    )
    if rc != 0:
        raise RuntimeError(f"dense_attention_reference failed with rc={rc}")

    return DenseRefResult(
        out_fp64=[ float(out64[i]) for i in range(n_out) ],
        out_fp32_twopass=[ float(out32[i]) for i in range(n_out) ],
        min_logit=float(stats.min_logit),
        max_logit=float(stats.max_logit),
        start_tok=int(stats.start_tok),
        valid_kv_tokens=int(stats.valid_kv_tokens),
        naive_fp32_overflow_heads=int(stats.naive_fp32_overflow_heads),
    )


def dense_attention_pure_python_fp64(
    q_f32: array.array,
    k_fp16: array.array,
    v_fp16: array.array,
    seq_len: int,
    local_mode: bool,
) -> List[float]:
    """100% pure-Python stdlib dense FP64 reference (independent of C library)."""
    head_dim = 256
    scale = 0.0625
    start_tok = max(0, seq_len - 512) if local_mode else 0
    valid_len = seq_len - start_tok

    k_f64 = struct.unpack(f"<{valid_len * head_dim}e", k_fp16[start_tok * head_dim : seq_len * head_dim].tobytes())
    v_f64 = struct.unpack(f"<{valid_len * head_dim}e", v_fp16[start_tok * head_dim : seq_len * head_dim].tobytes())

    out: List[float] = [0.0] * (4 * head_dim)
    for h in range(4):
        qh = q_f32[h * head_dim : (h + 1) * head_dim]
        logits = [0.0] * valid_len
        for idx in range(valid_len):
            base = idx * head_dim
            dot = 0.0
            for d in range(head_dim):
                dot += float(qh[d]) * k_f64[base + d]
            logits[idx] = dot * scale
        m = max(logits)
        weights = [math.exp(s - m) for s in logits]
        denom = 0.0
        for w in weights:
            denom += w
        for d in range(head_dim):
            acc = 0.0
            for idx in range(valid_len):
                acc += weights[idx] * v_f64[idx * head_dim + d]
            out[h * head_dim + d] = acc / denom
    return out
