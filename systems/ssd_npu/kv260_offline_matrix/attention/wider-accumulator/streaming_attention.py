"""Blockwise Online-Stable Softmax & Shared-KV Streaming Model + Tile/DMA Schedule.

Provides:
  1. ctypes wrapper around c_stream_online.c (4Q / 1-shared-KV blockwise online
     stable FP32 softmax over FP16 K/V tiles of size 32, 64, 128).
  2. Pure-Python stdlib online-softmax verifier for cross-checking the C kernel.
  3. Exact AXI4 4 KiB & W=512 ring-buffer DMA descriptor schedule + FNV-1a 32-bit
     digest model (matching rtl/kv_attn_tile_sched.v bit-for-bit).
  4. KV260 Gemma-3-270M architectural resource & 18-layer latency calculator.
"""

from __future__ import annotations

import array
import ctypes
import math
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

HERE = Path(__file__).resolve().parent
BUILD_LIB_DIR = HERE / "build_lib"

FNV1A_OFFSET_BASIS_32 = 0x811C9DC5
FNV1A_PRIME_32 = 0x01000193
MASK32 = 0xFFFFFFFF


class _CStreamOnlineStats(ctypes.Structure):
    _fields_ = [
        ("valid_kv_tokens", ctypes.c_uint32),
        ("tiles_issued", ctypes.c_uint32),
        ("tail_tokens", ctypes.c_uint32),
        ("k_bytes_read", ctypes.c_uint64),
        ("v_bytes_read", ctypes.c_uint64),
        ("rescale_events", ctypes.c_uint32),
        ("nan_inf_count", ctypes.c_uint32),
    ]


@dataclass(frozen=True)
class StreamOnlineResult:
    out_fp32: List[float]
    valid_kv_tokens: int
    tiles_issued: int
    tail_tokens: int
    k_bytes_read: int
    v_bytes_read: int
    rescale_events: int
    nan_inf_count: int
    out_fp64_pre_round: List[float] | None = None


_STREAM_V1_LIB_CACHE = None
_STREAM_V2_LIB_CACHE = None


def _compile_c_dylib(c_src: Path, so_path: Path) -> None:
    BUILD_LIB_DIR.mkdir(parents=True, exist_ok=True)
    deps = [c_src]
    if c_src.name == "c_stream_online.c":
        deps.append(HERE / "c_stream_online_v2.c")
    newest_src = max(p.stat().st_mtime for p in deps if p.exists())
    if (not so_path.exists()) or (newest_src > so_path.stat().st_mtime):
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


def load_stream_online_v1_lib() -> ctypes.CDLL:
    global _STREAM_V1_LIB_CACHE
    if _STREAM_V1_LIB_CACHE is not None:
        return _STREAM_V1_LIB_CACHE
    so_path = BUILD_LIB_DIR / "libc_stream_online_v1.dylib"
    _compile_c_dylib(HERE / "c_stream_online_v1.c", so_path)
    lib = ctypes.CDLL(str(so_path))
    lib.streaming_attention_online_fp32.argtypes = [
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint16),
        ctypes.POINTER(ctypes.c_uint16),
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(_CStreamOnlineStats),
    ]
    lib.streaming_attention_online_fp32.restype = ctypes.c_int
    _STREAM_V1_LIB_CACHE = lib
    return lib


def load_stream_online_lib() -> ctypes.CDLL:
    global _STREAM_V2_LIB_CACHE
    if _STREAM_V2_LIB_CACHE is not None:
        return _STREAM_V2_LIB_CACHE
    so_v2 = BUILD_LIB_DIR / "libc_stream_online_v2.dylib"
    so_default = BUILD_LIB_DIR / "libc_stream_online.dylib"
    _compile_c_dylib(HERE / "c_stream_online_v2.c", so_v2)
    _compile_c_dylib(HERE / "c_stream_online.c", so_default)

    lib = ctypes.CDLL(str(so_v2))
    lib.streaming_attention_online_fp32.argtypes = [
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint16),
        ctypes.POINTER(ctypes.c_uint16),
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(_CStreamOnlineStats),
    ]
    lib.streaming_attention_online_fp32.restype = ctypes.c_int

    lib.streaming_attention_online_v2_dual.argtypes = [
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint16),
        ctypes.POINTER(ctypes.c_uint16),
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_double),
        ctypes.POINTER(_CStreamOnlineStats),
    ]
    lib.streaming_attention_online_v2_dual.restype = ctypes.c_int
    _STREAM_V2_LIB_CACHE = lib
    return lib


def pack_ring_buffer_w512(
    linear_fp16: array.array,
    seq_len: int,
    ring_head_tok: int,
    head_dim: int = 256,
) -> array.array:
    """Pack the active min(seq_len, 512) window into a 512-slot circular KV buffer."""
    start_tok = max(0, seq_len - 512)
    valid_len = seq_len - start_tok
    # Fill unused slots with NaN (0x7E00) to prove out-of-window / tail slots are NEVER read!
    ring = array.array("H", [0x7E00] * (512 * head_dim))
    for i in range(valid_len):
        slot = (ring_head_tok + i) & 511
        src_off = (start_tok + i) * head_dim
        dst_off = slot * head_dim
        ring[dst_off : dst_off + head_dim] = linear_fp16[src_off : src_off + head_dim]
    return ring


def run_streaming_online_v1_fp32(
    q_f32: array.array,
    k_fp16: array.array,
    v_fp16: array.array,
    seq_len: int,
    tile_tokens: int,
    local_mode: bool,
    ring_en: bool = False,
    ring_head_tok: int = 0,
) -> StreamOnlineResult:
    """Run retained V1 (binary32 sequential dot + binary32 online state)."""
    lib = load_stream_online_v1_lib()
    n_out = 4 * 256
    buf_elems = len(k_fp16)

    q_buf = (ctypes.c_float * n_out).from_buffer_copy(q_f32.tobytes())
    k_buf = (ctypes.c_uint16 * buf_elems).from_buffer_copy(k_fp16.tobytes())
    v_buf = (ctypes.c_uint16 * buf_elems).from_buffer_copy(v_fp16.tobytes())
    out_buf = (ctypes.c_float * n_out)()
    stats = _CStreamOnlineStats()

    rc = lib.streaming_attention_online_fp32(
        q_buf,
        k_buf,
        v_buf,
        ctypes.c_uint32(seq_len),
        ctypes.c_uint32(tile_tokens),
        ctypes.c_uint32(1 if local_mode else 0),
        ctypes.c_uint32(1 if ring_en else 0),
        ctypes.c_uint32(ring_head_tok & 511),
        out_buf,
        ctypes.byref(stats),
    )
    if rc != 0:
        raise RuntimeError(f"V1 streaming_attention_online_fp32 failed with rc={rc}")

    return StreamOnlineResult(
        out_fp32=[float(out_buf[i]) for i in range(n_out)],
        valid_kv_tokens=int(stats.valid_kv_tokens),
        tiles_issued=int(stats.tiles_issued),
        tail_tokens=int(stats.tail_tokens),
        k_bytes_read=int(stats.k_bytes_read),
        v_bytes_read=int(stats.v_bytes_read),
        rescale_events=int(stats.rescale_events),
        nan_inf_count=int(stats.nan_inf_count),
    )


def run_streaming_online_fp32(
    q_f32: array.array,
    k_fp16: array.array,
    v_fp16: array.array,
    seq_len: int,
    tile_tokens: int,
    local_mode: bool,
    ring_en: bool = False,
    ring_head_tok: int = 0,
) -> StreamOnlineResult:
    """Run V2 wider-accumulation (binary64 internal -> single-RNE binary32 output)."""
    lib = load_stream_online_lib()
    n_out = 4 * 256
    buf_elems = len(k_fp16)

    q_buf = (ctypes.c_float * n_out).from_buffer_copy(q_f32.tobytes())
    k_buf = (ctypes.c_uint16 * buf_elems).from_buffer_copy(k_fp16.tobytes())
    v_buf = (ctypes.c_uint16 * buf_elems).from_buffer_copy(v_fp16.tobytes())
    out_buf32 = (ctypes.c_float * n_out)()
    out_buf64 = (ctypes.c_double * n_out)()
    stats = _CStreamOnlineStats()

    rc = lib.streaming_attention_online_v2_dual(
        q_buf,
        k_buf,
        v_buf,
        ctypes.c_uint32(seq_len),
        ctypes.c_uint32(tile_tokens),
        ctypes.c_uint32(1 if local_mode else 0),
        ctypes.c_uint32(1 if ring_en else 0),
        ctypes.c_uint32(ring_head_tok & 511),
        out_buf32,
        out_buf64,
        ctypes.byref(stats),
    )
    if rc != 0:
        raise RuntimeError(f"V2 streaming_attention_online_v2_dual failed with rc={rc}")

    return StreamOnlineResult(
        out_fp32=[float(out_buf32[i]) for i in range(n_out)],
        valid_kv_tokens=int(stats.valid_kv_tokens),
        tiles_issued=int(stats.tiles_issued),
        tail_tokens=int(stats.tail_tokens),
        k_bytes_read=int(stats.k_bytes_read),
        v_bytes_read=int(stats.v_bytes_read),
        rescale_events=int(stats.rescale_events),
        nan_inf_count=int(stats.nan_inf_count),
        out_fp64_pre_round=[float(out_buf64[i]) for i in range(n_out)],
    )


def _f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


def streaming_attention_pure_python_v1_fp32(
    q_f32: array.array,
    k_fp16: array.array,
    v_fp16: array.array,
    seq_len: int,
    tile_tokens: int,
    local_mode: bool,
) -> List[float]:
    """Pure-Python stdlib verifier for V1 (sequential binary32 dot + binary32 state)."""
    head_dim = 256
    start_tok = max(0, seq_len - 512) if local_mode else 0
    valid_len = seq_len - start_tok
    num_tiles = (valid_len + tile_tokens - 1) // tile_tokens

    m_state = [-math.inf] * 4
    l_state = [0.0] * 4
    o_acc = [[0.0] * head_dim for _ in range(4)]

    for tile_idx in range(num_tiles):
        off = tile_idx * tile_tokens
        t_valid = min(tile_tokens, valid_len - off)
        t0 = start_tok + off
        k_tile = struct.unpack(
            f"<{t_valid * head_dim}e",
            k_fp16[t0 * head_dim : (t0 + t_valid) * head_dim].tobytes(),
        )
        v_tile = struct.unpack(
            f"<{t_valid * head_dim}e",
            v_fp16[t0 * head_dim : (t0 + t_valid) * head_dim].tobytes(),
        )

        s_tile = [[0.0] * t_valid for _ in range(4)]
        for k in range(t_valid):
            k_base = k * head_dim
            for h in range(4):
                q_base = h * head_dim
                dot = 0.0
                for d in range(head_dim):
                    dot = _f32(dot + _f32(q_f32[q_base + d] * k_tile[k_base + d]))
                s_tile[h][k] = _f32(dot * 0.0625)

        for h in range(4):
            m_tile = max(s_tile[h])
            m_prev = m_state[h]
            m_new = m_tile if m_tile > m_prev else m_prev
            alpha = 0.0 if m_prev == -math.inf else _f32(math.exp(_f32(m_prev - m_new)))
            l_state[h] = _f32(l_state[h] * alpha)
            for d in range(head_dim):
                o_acc[h][d] = _f32(o_acc[h][d] * alpha)
            for k in range(t_valid):
                p_hk = _f32(math.exp(_f32(s_tile[h][k] - m_new)))
                l_state[h] = _f32(l_state[h] + p_hk)
                v_base = k * head_dim
                for d in range(head_dim):
                    o_acc[h][d] = _f32(o_acc[h][d] + _f32(p_hk * v_tile[v_base + d]))
            m_state[h] = m_new

    out = [0.0] * (4 * head_dim)
    for h in range(4):
        for d in range(head_dim):
            out[h * head_dim + d] = _f32(o_acc[h][d] / l_state[h])
    return out


def streaming_attention_pure_python_fp32(
    q_f32: array.array,
    k_fp16: array.array,
    v_fp16: array.array,
    seq_len: int,
    tile_tokens: int,
    local_mode: bool,
) -> List[float]:
    """Pure-Python stdlib verifier for V2 (binary64 internal accumulation -> single-RNE binary32 output)."""
    head_dim = 256
    start_tok = max(0, seq_len - 512) if local_mode else 0
    valid_len = seq_len - start_tok
    num_tiles = (valid_len + tile_tokens - 1) // tile_tokens

    m_state = [-math.inf] * 4
    l_state = [0.0] * 4
    o_acc = [[0.0] * head_dim for _ in range(4)]

    for tile_idx in range(num_tiles):
        off = tile_idx * tile_tokens
        t_valid = min(tile_tokens, valid_len - off)
        t0 = start_tok + off
        k_tile = struct.unpack(
            f"<{t_valid * head_dim}e",
            k_fp16[t0 * head_dim : (t0 + t_valid) * head_dim].tobytes(),
        )
        v_tile = struct.unpack(
            f"<{t_valid * head_dim}e",
            v_fp16[t0 * head_dim : (t0 + t_valid) * head_dim].tobytes(),
        )

        s_tile = [[0.0] * t_valid for _ in range(4)]
        for k in range(t_valid):
            k_base = k * head_dim
            for h in range(4):
                q_base = h * head_dim
                dot = 0.0
                for d in range(head_dim):
                    dot += float(q_f32[q_base + d]) * float(k_tile[k_base + d])
                s_tile[h][k] = dot * 0.0625

        for h in range(4):
            m_tile = max(s_tile[h])
            m_prev = m_state[h]
            m_new = m_tile if m_tile > m_prev else m_prev
            alpha = 0.0 if m_prev == -math.inf else math.exp(m_prev - m_new)
            l_state[h] = l_state[h] * alpha
            for d in range(head_dim):
                o_acc[h][d] = o_acc[h][d] * alpha
            for k in range(t_valid):
                p_hk = math.exp(s_tile[h][k] - m_new)
                l_state[h] = l_state[h] + p_hk
                v_base = k * head_dim
                for d in range(head_dim):
                    o_acc[h][d] = o_acc[h][d] + (p_hk * float(v_tile[v_base + d]))
            m_state[h] = m_new

    out = [0.0] * (4 * head_dim)
    for h in range(4):
        for d in range(head_dim):
            out[h * head_dim + d] = _f32(o_acc[h][d] / l_state[h])
    return out


def compute_error_metrics(candidate: List[float], reference: List[float]) -> Dict[str, float]:
    """Compute max_abs_err, mean_abs_err, rmse, max_rel_err, cosine_sim, nan_inf_count."""
    assert len(candidate) == len(reference)
    n = len(candidate)
    max_abs = 0.0
    sum_abs = 0.0
    sum_sq = 0.0
    max_rel = 0.0
    dot_cr = 0.0
    norm_c = 0.0
    norm_r = 0.0
    bad = 0

    for c, r in zip(candidate, reference):
        if not math.isfinite(c):
            bad += 1
            continue
        diff = abs(c - r)
        if diff > max_abs:
            max_abs = diff
        sum_abs += diff
        sum_sq += diff * diff
        denom = max(abs(r), 1.0e-6)
        rel = diff / denom
        if rel > max_rel:
            max_rel = rel
        dot_cr += c * r
        norm_c += c * c
        norm_r += r * r

    cos_sim = dot_cr / math.sqrt(norm_c * norm_r) if (norm_c > 0.0 and norm_r > 0.0) else 1.0
    return {
        "max_abs_err": max_abs,
        "mean_abs_err": sum_abs / n,
        "rmse": math.sqrt(sum_sq / n),
        "max_rel_err": max_rel,
        "cosine_sim": cos_sim,
        "nan_inf_count": bad,
    }


def hash_descriptor_32bit_word_stride(digest: int, word0: int, word1: int) -> int:
    """32-bit word-stride FNV-1a update over two 32-bit descriptor words (4-byte stride)."""
    h1 = ((digest ^ (word0 & MASK32)) * FNV1A_PRIME_32) & MASK32
    return ((h1 ^ (word1 & MASK32)) * FNV1A_PRIME_32) & MASK32


def compute_aperture_extent_bytes(seq_len: int, ring_en: bool) -> int:
    """Separate required 34-bit aperture extent: W=512 local-ring (256 KiB) vs linear (seq_len * 512 B)."""
    return 262144 if ring_en else seq_len * 512


def validate_tile_dma_cfg(
    seq_len: int,
    tile_tokens: int,
    local_mode: bool,
    ring_en: bool = False,
    k_base_addr: int = 0x10000000,
    v_base_addr: int = 0x20000000,
) -> Tuple[bool, str]:
    """Synchronized configuration & extended-precision (>32-bit) no-wrap check matching RTL cfg_ok."""
    if seq_len <= 0 or seq_len > 65535:
        return False, "seq_len_out_of_range"
    if tile_tokens not in (32, 64, 128):
        return False, "unsupported_tile_tokens"
    if ring_en and not local_mode:
        return False, "ring_en_requires_local_mode"
    if k_base_addr < 0 or v_base_addr < 0 or k_base_addr > MASK32 or v_base_addr > MASK32:
        return False, "base_outside_u32"
    if (k_base_addr & 0xF) != 0 or (v_base_addr & 0xF) != 0:
        return False, "unaligned_16b_base"
    extent_bytes = compute_aperture_extent_bytes(seq_len=seq_len, ring_en=ring_en)
    if (k_base_addr + extent_bytes) > (1 << 32) or (v_base_addr + extent_bytes) > (1 << 32):
        return False, "base_plus_extent_wraps_32bit"
    return True, "ok"


def model_tile_dma_schedule(
    seq_len: int,
    tile_tokens: int,
    local_mode: bool,
    ring_en: bool = False,
    ring_head_tok: int = 0,
    k_base_addr: int = 0x10000000,
    v_base_addr: int = 0x20000000,
    emit_descriptors: bool = False,
) -> Dict[str, object]:
    """Exact bit-accurate architectural model of rtl/kv_attn_tile_sched.v."""
    ok, reason = validate_tile_dma_cfg(
        seq_len=seq_len,
        tile_tokens=tile_tokens,
        local_mode=local_mode,
        ring_en=ring_en,
        k_base_addr=k_base_addr,
        v_base_addr=v_base_addr,
    )
    if not ok:
        raise ValueError(f"Invalid configuration ({reason})")

    extent_bytes = compute_aperture_extent_bytes(seq_len=seq_len, ring_en=ring_en)
    start_tok = max(0, seq_len - 512) if local_mode else 0
    valid_len = seq_len - start_tok
    num_tiles = (valid_len + tile_tokens - 1) // tile_tokens

    digest = FNV1A_OFFSET_BASIS_32
    dma_cmd_count = 0
    k_bytes_read = 0
    v_bytes_read = 0
    total_beats = 0
    split_4k_count = 0
    ring_wrap_splits = 0
    min_burst_bytes = 4096
    max_burst_bytes = 0
    descriptors = []

    for tile_idx in range(num_tiles):
        tile_off = tile_idx * tile_tokens
        t_valid = min(tile_tokens, valid_len - tile_off)

        for is_v in (0, 1):
            base_addr = v_base_addr if is_v else k_base_addr
            spans: List[Tuple[int, int]] = []
            if not ring_en:
                tok0 = start_tok + tile_off
                spans.append((base_addr + tok0 * 512, t_valid * 512))
            else:
                slot0 = (ring_head_tok + tile_off) & 511
                before_wrap = 512 - slot0
                if t_valid <= before_wrap:
                    spans.append((base_addr + slot0 * 512, t_valid * 512))
                else:
                    tok_part0 = before_wrap
                    tok_part1 = t_valid - tok_part0
                    spans.append((base_addr + slot0 * 512, tok_part0 * 512))
                    spans.append((base_addr, tok_part1 * 512))
                    ring_wrap_splits += 1

            for span_idx, (span_addr, span_bytes) in enumerate(spans):
                if span_addr + span_bytes > (1 << 32):
                    raise AssertionError("Extended span exceeded 32-bit aperture despite cfg guard")
                cur_addr = span_addr
                rem_bytes = span_bytes
                is_last_span = span_idx == (len(spans) - 1)

                while rem_bytes > 0:
                    bytes_to_4k = 4096 - (cur_addr & 0xFFF)
                    burst_bytes = rem_bytes if rem_bytes <= bytes_to_4k else bytes_to_4k
                    if rem_bytes > bytes_to_4k:
                        split_4k_count += 1
                    if burst_bytes < min_burst_bytes:
                        min_burst_bytes = burst_bytes
                    if burst_bytes > max_burst_bytes:
                        max_burst_bytes = burst_bytes

                    beats = burst_bytes >> 4
                    rem_after = rem_bytes - burst_bytes
                    is_last_sub = 1 if (is_last_span and rem_after == 0) else 0
                    is_seq_last = 1 if (tile_idx == (num_tiles - 1) and is_v == 1 and is_last_sub == 1) else 0

                    word0 = cur_addr & MASK32
                    word1 = (
                        ((is_seq_last & 1) << 31)
                        | ((is_last_sub & 1) << 30)
                        | ((is_v & 1) << 29)
                        | ((tile_idx & 0xFFF) << 17)
                        | ((t_valid & 0xFF) << 9)
                        | (beats & 0x1FF)
                    ) & MASK32
                    digest = hash_descriptor_32bit_word_stride(digest, word0, word1)

                    dma_cmd_count += 1
                    total_beats += beats
                    if is_v:
                        v_bytes_read += burst_bytes
                    else:
                        k_bytes_read += burst_bytes

                    if emit_descriptors:
                        descriptors.append(
                            {
                                "tile_idx": tile_idx,
                                "is_v": is_v,
                                "addr": f"0x{cur_addr:08x}",
                                "bytes": burst_bytes,
                                "beats": beats,
                                "tile_valid_tok": t_valid,
                                "tile_last_sub": is_last_sub,
                                "seq_last": is_seq_last,
                            }
                        )

                    cur_addr = cur_addr + burst_bytes
                    rem_bytes = rem_after

    out: Dict[str, object] = {
        "seq_len": seq_len,
        "tile_tokens": tile_tokens,
        "local_mode": bool(local_mode),
        "ring_en": bool(ring_en),
        "ring_head_tok": ring_head_tok & 511,
        "aperture_extent_bytes": extent_bytes,
        "start_tok": start_tok,
        "valid_kv_tokens": valid_len,
        "tiles_issued": num_tiles,
        "tail_tokens": valid_len - (num_tiles - 1) * tile_tokens,
        "dma_cmd_count": dma_cmd_count,
        "min_burst_bytes": min_burst_bytes,
        "max_burst_bytes": max_burst_bytes,
        "k_bytes_read": k_bytes_read,
        "v_bytes_read": v_bytes_read,
        "total_kv_bytes": k_bytes_read + v_bytes_read,
        "naive_no_gqa_kv_bytes": 4 * (k_bytes_read + v_bytes_read),
        "gqa_kv_reuse_factor": 4.0,
        "total_beats": total_beats,
        "split_4k_count": split_4k_count,
        "ring_wrap_splits": ring_wrap_splits,
        "hash_stride_bytes": 4,
        "sched_digest": f"0x{digest:08x}",
        "sched_digest_u32": digest,
    }
    if emit_descriptors:
        out["descriptors"] = descriptors
    return out


def model_kv260_arch_metrics(seq_len: int, tile_tokens: int) -> Dict[str, object]:
    """Model KV260 BRAM footprint and 18-layer Gemma-3-270M (15 local + 3 global) timing."""
    local_eff = min(seq_len, 512)
    global_eff = seq_len

    local_kv_bytes_per_layer = local_eff * 1024
    global_kv_bytes_per_layer = global_eff * 1024
    total_18layer_kv_bytes = 15 * local_kv_bytes_per_layer + 3 * global_kv_bytes_per_layer
    all_global_18layer_kv_bytes = 18 * global_kv_bytes_per_layer

    # Tile SRAM footprint on XCK26 (144 RAMB36E2 = 4.5 KiB nominal / 4 KiB power-of-two data)
    single_buf_kv_kib = (2 * tile_tokens * 512) // 1024
    pingpong_kv_kib = 2 * single_buf_kv_kib
    ramb36_pingpong = pingpong_kv_kib // 4  # 16, 32, 64 RAMB36E2 for T_b = 32, 64, 128
    score_buf_bytes = 4 * tile_tokens * 4   # 4 Q heads * T_b * FP32
    state_buf_bytes = 4 * (256 + 2) * 4     # 4 Q heads * (o_acc[256] + m + l) = 4,128 B

    # Compute FLOPs across 18 layers (15 local + 3 global), 4 Q heads, D=256:
    # QK^T: 4 * 256 * 2 FLOPs/tok = 2048 FLOPs/tok; PV: 2048 FLOPs/tok -> ~4096 MAC-equiv FLOPs/tok
    total_eff_tok_18l = 15 * local_eff + 3 * global_eff
    macs_18l = total_eff_tok_18l * (4 * 256 * 2)  # QK + PV MACs

    # DDR transfer times at measured 2-HP (6.751 GB/s) and projected 4-HP (12.0 GB/s)
    ddr_ms_2hp = (total_18layer_kv_bytes / 6.751e9) * 1.0e3
    ddr_ms_4hp = (total_18layer_kv_bytes / 12.000e9) * 1.0e3
    # Compute floor with 128 FP16/FP32 MAC/cycle @ 200 MHz (25.6 GMAC/s) + tile softmax overhead
    tiles_18l = 15 * ((local_eff + tile_tokens - 1) // tile_tokens) + 3 * ((global_eff + tile_tokens - 1) // tile_tokens)
    tile_epilogue_cycles = tiles_18l * (16 + tile_tokens)  # pipeline fill + max/rescale overhead per tile
    compute_ms_128mac_200mhz = ((macs_18l / 128.0) + tile_epilogue_cycles) / 200.0e6 * 1.0e3

    return {
        "seq_len": seq_len,
        "tile_tokens": tile_tokens,
        "local_eff_tokens": local_eff,
        "global_eff_tokens": global_eff,
        "total_18layer_kv_bytes": total_18layer_kv_bytes,
        "total_18layer_kv_mib": round(total_18layer_kv_bytes / (1024.0 * 1024.0), 4),
        "sliding_window_kv_saving_ratio": round(all_global_18layer_kv_bytes / total_18layer_kv_bytes, 4),
        "pingpong_tile_sram_kib": pingpong_kv_kib,
        "xck26_ramb36_pingpong": ramb36_pingpong,
        "xck26_ramb36_pct_of_144": round(100.0 * ramb36_pingpong / 144.0, 2),
        "score_sram_bytes": score_buf_bytes,
        "online_state_bytes": state_buf_bytes,
        "ddr_kv_only_ms_at_6p75gbs_2hp": round(ddr_ms_2hp, 4),
        "ddr_kv_only_ms_at_12p0gbs_4hp": round(ddr_ms_4hp, 4),
        "compute_ms_128mac_200mhz": round(compute_ms_128mac_200mhz, 4),
        "pipelined_18layer_est_ms_4hp_1ioctl": round(max(ddr_ms_4hp, compute_ms_128mac_200mhz) + 0.035, 4),
        "per_layer_18_ioctl_penalty_ms": round(18 * 0.030, 4),
    }
