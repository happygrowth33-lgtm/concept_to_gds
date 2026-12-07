#!/usr/bin/env python3
"""Independent specification-derived behavioral and cycle/E2E model for Gemma GQA attention.

Implements GQA-AREA-01..07 independently of the RTL:
  - Exact Cortex-A53 glibc expf(-x) (IEEE-754 binary64 table + degree-3 polynomial)
  - Exact ARMv8 binary32 fmaf (contracted denominator and P*V updates) and binary16 rounding
  - Directed corner cases and reproducible seeded randomized test generation
  - Cycle-level and Gemma 3 270M end-to-end workload tradeoff comparison
"""
import argparse
import ctypes
import hashlib
import json
import math
import random
import struct
from pathlib import Path

_LIBM = ctypes.CDLL(None)
_LIBM.fmaf.argtypes = [ctypes.c_float, ctypes.c_float, ctypes.c_float]
_LIBM.fmaf.restype = ctypes.c_float

# glibc sysdeps/ieee754/flt-32/e_expf.c 32-entry 2^(-j/32) / 2^(k/32) table (matches expf_table.vh)
EXPF_TABLE = (
    0x3FF0000000000000, 0x3FEFD9B0D3158574, 0x3FEFB5586CF9890F, 0x3FEF9301D0125B51,
    0x3FEF72B83C7D517B, 0x3FEF54873168B9AA, 0x3FEF387A6E756238, 0x3FEF1E9DF51FDEE1,
    0x3FEF06FE0A31B715, 0x3FEEF1A7373AA9CB, 0x3FEEDEA64C123422, 0x3FEECE086061892D,
    0x3FEEBFDAD5362A27, 0x3FEEB42B569D4F82, 0x3FEEAB07DD485429, 0x3FEEA47EB03A5585,
    0x3FEEA09E667F3BCD, 0x3FEE9F75E8EC5F74, 0x3FEEA11473EB0187, 0x3FEEA589994CCE13,
    0x3FEEACE5422AA0DB, 0x3FEEB737B0CDC5E5, 0x3FEEC49182A3F090, 0x3FEED503B23E255D,
    0x3FEEE89F995AD3AD, 0x3FEEFF76F2FB5E47, 0x3FEF199BDD85529C, 0x3FEF3720DCEF9069,
    0x3FEF5818DCFBA487, 0x3FEF7C97337B9B5F, 0x3FEFA4AFA2A490DA, 0x3FEFD0765B6E4540,
)
INVLN2_F64 = struct.unpack("<d", struct.pack("<Q", 0x40471547652B82FE))[0]
C0_F64 = struct.unpack("<d", struct.pack("<Q", 0x3EBC6AF84B912394))[0]
C1_F64 = struct.unpack("<d", struct.pack("<Q", 0x3F2EBFCE50FAC4F3))[0]
C2_F64 = struct.unpack("<d", struct.pack("<Q", 0x3F962E42FF0C52D6))[0]

# Gemma 3 270M architecture & measured 45165b3 non-attention cycle baseline
LAYERS = 18
LOCAL_LAYERS = 15
GLOBAL_LAYERS = 3
LOCAL_WINDOW = 512
# Measured on 45165b3 full-top Verilator replay (integ-ffn4-rope-run/sys-45165b3-normal & full-head.log):
# Warm-up token non-attention body (ops 2,3,4,5,8,9,10,12,16,17 across 18 layers): 3,216,781 cycles
# Gathered token final RMSNorm (op 4: 5,233) + Quantize (op 5: 4,677) + Vocab Head (op 14: 3,145,804)
NON_ATTN_WARMUP_CYCLES = 3_216_781
FINAL_NORM_QUANT_CYCLES = 5_233 + 4_677
VOCAB_HEAD_OP14_CYCLES = 3_145_804
NON_ATTN_DECODE_CYCLES = NON_ATTN_WARMUP_CYCLES + FINAL_NORM_QUANT_CYCLES + VOCAB_HEAD_OP14_CYCLES


def u32_to_f32(u: int) -> float:
    return struct.unpack("<f", struct.pack("<I", u & 0xFFFFFFFF))[0]


def f32_to_u32(x: float) -> int:
    return struct.unpack("<I", struct.pack("<f", x))[0]


def f32_add(a_u32: int, b_u32: int) -> int:
    return f32_to_u32(u32_to_f32(a_u32) + u32_to_f32(b_u32))


def f32_sub(a_u32: int, b_u32: int) -> int:
    return f32_to_u32(u32_to_f32(a_u32) - u32_to_f32(b_u32))


def f32_mul(a_u32: int, b_u32: int) -> int:
    return f32_to_u32(u32_to_f32(a_u32) * u32_to_f32(b_u32))


def f32_div(a_u32: int, b_u32: int) -> int:
    return f32_to_u32(u32_to_f32(a_u32) / u32_to_f32(b_u32))


def f32_fma(a_u32: int, b_u32: int, c_u32: int) -> int:
    res = _LIBM.fmaf(u32_to_f32(a_u32), u32_to_f32(b_u32), u32_to_f32(c_u32))
    return f32_to_u32(res)


def f32_to_f16_bits(u: int) -> int:
    """IEEE-754 binary32 -> binary16 round-to-nearest-even."""
    val = u32_to_f32(u)
    if math.isnan(val):
        return 0x7E00 | ((u >> 31) << 15)
    try:
        return struct.unpack("<H", struct.pack("<e", val))[0]
    except OverflowError:
        return ((u >> 31) << 15) | 0x7C00


def f16_bits_to_f32(h: int) -> int:
    """IEEE-754 binary16 -> binary32 exact widen."""
    val = struct.unpack("<e", struct.pack("<H", h & 0xFFFF))[0]
    return f32_to_u32(val)


def ordered_key(u: int) -> int:
    if (u & 0x7FFFFFFF) == 0:
        return 0x80000000
    if u & 0x80000000:
        return (~u) & 0xFFFFFFFF
    return u | 0x80000000


def glibc_expf_neg_or_zero(arg_u32: int) -> int:
    """Exact board glibc / kv_exp_neg_f32_folded evaluation for non-positive binary32 input."""
    if (arg_u32 & 0x80000000) and (arg_u32 & 0x7FFFFFFF) > 0x42CFF1B4:
        return 0x00000000
    x = float(u32_to_f32(arg_u32))
    z = x * INVLN2_F64
    # round-to-nearest, ties-away (HardFloat round_nearest_maxMag = 3'b100)
    if z >= 0.0:
        ki = int(math.floor(z + 0.5))
    else:
        ki = -int(math.floor(-z + 0.5))
    ki_14 = ki & 0x3FFF
    if ki_14 & 0x2000:
        ki_signed = ki_14 - 0x4000
    else:
        ki_signed = ki_14
    r = z - float(ki_signed)
    base = EXPF_TABLE[ki_14 & 0x1F]
    # Sign-extended 14-bit ki shifted to bit 47 added to table_entry (matches sbits in RTL)
    ki_ext17 = ki_signed & 0x1FFFF
    sbits = (base + (ki_ext17 << 47)) & 0xFFFFFFFFFFFFFFFF
    scale = struct.unpack("<d", struct.pack("<Q", sbits))[0]
    r2 = r * r
    poly = (C0_F64 * r + C1_F64) * r2 + (C2_F64 * r + 1.0)
    y64 = poly * scale
    return f32_to_u32(y64)


def run_gqa_spec(pos: int, cache_first: int, cache_count: int, local_window: int,
                 query_u32: list[int], bank_u32: list[int]) -> tuple[bool, list[int]]:
    """Execute one 4-head x 256-dim GQA command according to GQA-AREA-02..05.

    Returns (fault, outputs_u32[1024]).
    """
    first = (pos - 511) if (local_window and pos > 511) else 0
    cache_end = cache_first + cache_count
    if cache_first > first or pos >= cache_end or cache_end > 131072:
        return True, []

    # Narrow 4 x 256 FP32 query words to binary16
    q_half = [[0] * 256 for _ in range(4)]
    for h in range(4):
        for d in range(256):
            qh = f32_to_f16_bits(query_u32[h * 256 + d])
            if ((qh >> 10) & 0x1F) == 31:
                return True, []
            q_half[h][d] = qh

    maximum = [0] * 4
    mass = [0] * 4
    acc_half = [[0] * 256 for _ in range(4)]
    ONE_U32 = 0x3F800000

    for row_idx, key_pos in enumerate(range(first, pos + 1)):
        first_key = (row_idx == 0)
        base = (key_pos - cache_first) * 256
        k_wide = [0] * 256
        v_wide = [0] * 256
        for d in range(256):
            word = bank_u32[base + d]
            kh = word & 0xFFFF
            vh = (word >> 16) & 0xFFFF
            if ((kh >> 10) & 0x1F) == 31 or ((vh >> 10) & 0x1F) == 31:
                return True, []
            k_wide[d] = f16_bits_to_f32(kh)
            v_wide[d] = f16_bits_to_f32(vh)

        for h in range(4):
            # 16-bucket cyclic Q*K accumulation
            buckets = [0] * 16
            for d in range(256):
                prod = f32_mul(f16_bits_to_f32(q_half[h][d]), k_wide[d])
                addend = 0 if d < 16 else buckets[d & 15]
                buckets[d & 15] = f32_add(prod, addend)

            # Deterministic reduction tree: ((b[g]+b[8+g]) + (b[4+g]+b[12+g]))
            reduced = [0] * 4
            for g in range(4):
                left = f32_add(buckets[g], buckets[8 + g])
                right = f32_add(buckets[4 + g], buckets[12 + g])
                reduced[g] = f32_add(left, right)
            pair0 = f32_add(reduced[0], reduced[1])
            pair1 = f32_add(reduced[2], reduced[3])
            score = f32_add(pair0, pair1)

            raise_max = first_key or (ordered_key(score) > ordered_key(maximum[h]))
            delta = f32_sub(maximum[h] if raise_max else score, score if raise_max else maximum[h])
            if raise_max:
                maximum[h] = score

            exp_arg = 0xFF800000 if first_key else delta
            exp_val = glibc_expf_neg_or_zero(exp_arg)
            alpha = 0x00000000 if first_key else (exp_val if raise_max else ONE_U32)
            beta = ONE_U32 if raise_max else exp_val

            # Contracted binary32 FMA denominator update
            mass[h] = f32_fma(0x00000000 if first_key else mass[h], alpha, beta)

            # P*V update with intermediate binary16 rounding on scaled accumulator
            for d in range(256):
                acc_w = 0x00000000 if first_key else f16_bits_to_f32(acc_half[h][d])
                scaled_f32 = f32_mul(acc_w, alpha)
                scaled_h16 = f32_to_f16_bits(scaled_f32)
                scaled_w32 = f16_bits_to_f32(scaled_h16)
                pv_f32 = f32_fma(v_wide[d], beta, scaled_w32)
                acc_half[h][d] = f32_to_f16_bits(pv_f32)

    # Final reciprocal and head-order emission
    outputs: list[int] = []
    for h in range(4):
        inv = f32_div(ONE_U32, mass[h])
        for d in range(256):
            out_u32 = f32_mul(f16_bits_to_f32(acc_half[h][d]), inv)
            if ((out_u32 >> 23) & 0xFF) == 0xFF:
                return True, outputs
            outputs.append(out_u32)
    return False, outputs


def load_case(bin_path: Path):
    blob = bin_path.read_bytes()
    pos, first, count, local = struct.unpack_from("<4I", blob, 0)
    q_words = list(struct.unpack_from("<1024I", blob, 16))
    kv_words = list(struct.unpack_from(f"<{count * 256}I", blob, 16 + 4096))
    return pos, first, count, local, q_words, kv_words


def verify_panel(cases_dir: Path, gold_ext: str = ".gold") -> dict:
    tags = [t.strip() for t in (cases_dir / "list.txt").read_text().splitlines() if t.strip()]
    matched_cases = 0
    matched_words = 0
    total_words = 0
    mismatches = []
    for tag in tags:
        pos, first, count, local, q_words, kv_words = load_case(cases_dir / f"{tag}.bin")
        fault, outs = run_gqa_spec(pos, first, count, local, q_words, kv_words)
        gold_bytes = (cases_dir / f"{tag}{gold_ext}").read_bytes()
        gold_words = list(struct.unpack("<1024I", gold_bytes))
        total_words += 1024
        if fault or outs != gold_words:
            diffs = [i for i in range(min(len(outs), 1024)) if outs[i] != gold_words[i]]
            idx = diffs[0] if diffs else -1
            mismatches.append({
                "case": tag,
                "fault": fault,
                "diff_count": len(diffs),
                "first_index": idx,
                "got": hex(outs[idx]) if idx >= 0 else None,
                "expected": hex(gold_words[idx]) if idx >= 0 else None,
            })
        else:
            matched_cases += 1
            matched_words += 1024
    return {
        "cases_dir": str(cases_dir),
        "gold_ext": gold_ext,
        "total_cases": len(tags),
        "matched_cases": matched_cases,
        "total_words": total_words,
        "matched_words": matched_words,
        "mismatches": mismatches,
    }


def write_case(out_dir: Path, name: str, pos: int, first: int, count: int, local: int,
               q_words: list[int], kv_words: list[int]) -> None:
    assert len(q_words) == 1024 and len(kv_words) == count * 256
    fault, gold = run_gqa_spec(pos, first, count, local, q_words, kv_words)
    if fault:
        raise ValueError(f"Generated test {name} unexpectedly faulted")
    header = struct.pack("<4I", pos, first, count, local)
    q_bin = struct.pack("<1024I", *q_words)
    kv_bin = struct.pack(f"<{len(kv_words)}I", *kv_words)
    (out_dir / f"{name}.bin").write_bytes(header + q_bin + kv_bin)
    (out_dir / f"{name}.gold").write_bytes(struct.pack("<1024I", *gold))


def generate_tests(out_dir: Path, seed: int = 4516503) -> dict:
    """Generate directed edge cases and reproducible randomized test vectors."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    def rand_f32(scale: float = 0.25) -> int:
        return f32_to_u32(rng.uniform(-scale, scale))

    def pack_kv(kf: float, vf: float) -> int:
        kh = f32_to_f16_bits(f32_to_u32(kf))
        vh = f32_to_f16_bits(f32_to_u32(vf))
        return (vh << 16) | kh

    names = []

    # 1. Directed: K=1 single visible key (pos=0, local=1)
    q = [f32_to_u32(((i % 17) - 8) * 0.0625) for i in range(1024)]
    kv = [pack_kv(((d % 13) - 6) * 0.125, ((d % 19) - 9) * 0.25) for d in range(256)]
    write_case(out_dir, "dir-single-k1", 0, 0, 1, 1, q, kv)
    names.append("dir-single-k1")

    # 2. Directed: monotonic increasing vs decreasing vs tied attention scores across 8 keys
    q = [f32_to_u32(0.125 if (h % 2 == 0) else -0.125) for h in range(4) for _ in range(256)]
    kv = []
    for k in range(8):
        # Keys 0..3 strictly increasing for even heads, 4..5 tied, 6..7 decreasing
        amp = [-0.5, -0.1, 0.2, 0.75, 0.75, 0.75, -0.25, 0.9][k]
        for d in range(256):
            kv.append(pack_kv(amp * (1.0 + 0.002 * (d & 15)), ((-1) ** (k + d)) * (0.2 + 0.05 * k)))
    write_case(out_dir, "dir-max-transitions-k8", 7, 0, 8, 0, q, kv)
    names.append("dir-max-transitions-k8")

    # 3. Directed: signed zeros and subnormal binary16 K/V values
    q = [0x80000000 if (i % 5 == 0) else f32_to_u32(0.5 * ((i % 7) - 3)) for i in range(1024)]
    kv = []
    for k in range(4):
        for d in range(256):
            kh = 0x8000 if (d % 4 == 0) else (0x0001 + (d & 0x3F))  # -0.0 and FP16 subnormals
            vh = 0x8001 + ((k * 31 + d) & 0x00FF) if (d & 1) else f32_to_f16_bits(f32_to_u32(0.125 * (k + 1)))
            kv.append((vh << 16) | kh)
    write_case(out_dir, "dir-subnormal-signedzero-k4", 3, 0, 4, 1, q, kv)
    names.append("dir-subnormal-signedzero-k4")

    # 4. Directed: 512-token local sliding-window boundary (pos=511 -> 512 keys [0..511], pos=512 -> 512 keys [1..512], global pos=512 -> 513 keys [0..512])
    q_win = [rand_f32(0.15) for _ in range(1024)]
    kv_516 = [pack_kv(rng.uniform(-0.3, 0.3), rng.uniform(-0.5, 0.5)) for _ in range(516 * 256)]
    write_case(out_dir, "dir-local-edge-p511", 511, 0, 516, 1, q_win, kv_516)
    names.append("dir-local-edge-p511")
    write_case(out_dir, "dir-local-slide-p512", 512, 0, 516, 1, q_win, kv_516)
    names.append("dir-local-slide-p512")
    write_case(out_dir, "dir-global-full-p512", 512, 0, 516, 0, q_win, kv_516)
    names.append("dir-global-full-p512")

    # 5. Reproducible randomized cases across varied window offsets and lengths
    rand_shapes = [
        ("rand-s0-k3", 2, 0, 3, 1),
        ("rand-s1-k11", 15, 4, 16, 0),  # cache_first=0 required for global, wait: global requires first=0!
        ("rand-s2-k17", 16, 0, 20, 1),
        ("rand-s3-k33", 32, 0, 33, 0),
        ("rand-s4-k64", 63, 0, 64, 1),
        ("rand-s5-local-trim", 540, 20, 525, 1),  # first = 540-511 = 29 >= cache_first=20, end=545 > 540
    ]
    # Fix rand-s1-k11 to valid cache_first=0 for global
    rand_shapes[1] = ("rand-s1-k11", 10, 0, 14, 0)
    for tag, pos, c_first, c_count, loc in rand_shapes:
        rq = [rand_f32(0.35) for _ in range(1024)]
        rkv = [pack_kv(rng.uniform(-0.6, 0.6), rng.uniform(-1.0, 1.0)) for _ in range(c_count * 256)]
        write_case(out_dir, tag, pos, c_first, c_count, loc, rq, rkv)
        names.append(tag)

    (out_dir / "list.txt").write_text("\n".join(names) + "\n")
    manifest = {
        name: hashlib.sha256((out_dir / f"{name}.gold").read_bytes()).hexdigest()
        for name in names
    }
    (out_dir / "manifest.json").write_text(json.dumps({"seed": seed, "cases": manifest}, indent=2) + "\n")
    return {"seed": seed, "count": len(names), "cases": names}


def core_cycles_per_query(keys: int, lanes: int) -> int:
    """Exact unstalled core active_cycles for gemma_gqa_attention (GQA_FOLDED_EXP + GQA_OUTPUT_LOOKAHEAD)."""
    if lanes == 4:
        return 2157 + 609 * keys
    if lanes == 2:
        return 2157 + 1086 * keys
    raise ValueError(f"Unsupported lanes={lanes}")


def endpoint_cycles_per_query(keys: int, lanes: int) -> int:
    """Unstalled gemma_attention_endpoint cycles on 45165b3 full-decoder bus (pos=0..5 calibrated: 3504 + 609*K for 4L)."""
    # From sys-45165b3-normal/full.csv: K=1 -> 4113 (1 token anomaly +4), K=2 -> 4726, K=3 -> 5335, K=4 -> 5944, K=5 -> 6553, K=6 -> 7162 => 3508 + 609*K for K>=2
    per_key = 609 if lanes == 4 else 1086
    return 3508 + per_key * keys


def estimate_e2e(clock_mhz: float = 125.0) -> dict:
    """Compare 4-lane (Baseline / M4) vs 2-lane shared (S2) across fixed short and long Gemma 3 270M contexts."""
    contexts = [7, 29, 128, 512, 788, 2048]
    clock_hz = clock_mhz * 1e6
    rows = []
    for ctx in contexts:
        local_k = min(ctx, LOCAL_WINDOW)
        global_k = ctx
        total_keys_18l = LOCAL_LAYERS * local_k + GLOBAL_LAYERS * global_k

        c4_attn = LOCAL_LAYERS * endpoint_cycles_per_query(local_k, 4) + GLOBAL_LAYERS * endpoint_cycles_per_query(global_k, 4)
        c2_attn = LOCAL_LAYERS * endpoint_cycles_per_query(local_k, 2) + GLOBAL_LAYERS * endpoint_cycles_per_query(global_k, 2)

        c4_warmup = NON_ATTN_WARMUP_CYCLES + c4_attn
        c2_warmup = NON_ATTN_WARMUP_CYCLES + c2_attn

        c4_decode = NON_ATTN_DECODE_CYCLES + c4_attn
        c2_decode = NON_ATTN_DECODE_CYCLES + c2_attn

        rows.append({
            "context_keys": ctx,
            "local_layer_keys": local_k,
            "global_layer_keys": global_k,
            "sum_visible_keys_18_layers": total_keys_18l,
            "lanes4_baseline_and_M4": {
                "core_cycles_per_key": 609,
                "attn_18l_cycles": c4_attn,
                "prefill_token_cycles": c4_warmup,
                "decode_token_cycles": c4_decode,
                "decode_ms_at_clock": round(1e3 * c4_decode / clock_hz, 3),
                "decode_tok_per_s_at_clock": round(clock_hz / c4_decode, 3),
                "attn_share_of_decode_pct": round(100.0 * c4_attn / c4_decode, 2),
                "m4_delta_cycles": 0,
                "m4_decode_slowdown_pct": 0.0,
            },
            "lanes2_shared_S2": {
                "core_cycles_per_key": 1086,
                "delta_cycles_per_key": 477,
                "attn_18l_cycles": c2_attn,
                "attn_delta_cycles": c2_attn - c4_attn,
                "attn_cycle_ratio": round(c2_attn / c4_attn, 4),
                "prefill_token_cycles": c2_warmup,
                "prefill_slowdown_pct": round(100.0 * (c2_warmup - c4_warmup) / c4_warmup, 2),
                "decode_token_cycles": c2_decode,
                "decode_ms_at_clock": round(1e3 * c2_decode / clock_hz, 3),
                "decode_tok_per_s_at_clock": round(clock_hz / c2_decode, 3),
                "decode_slowdown_pct": round(100.0 * (c2_decode - c4_decode) / c4_decode, 2),
                "decode_throughput_ratio": round(c4_decode / c2_decode, 4),
                "attn_share_of_decode_pct": round(100.0 * c2_attn / c2_decode, 2),
            },
        })
    return {
        "fabric_clock_assumption_MHz": clock_mhz,
        "non_attention_45165b3_cycles": {
            "warmup_body_18_layers": NON_ATTN_WARMUP_CYCLES,
            "final_norm_and_quant": FINAL_NORM_QUANT_CYCLES,
            "vocab_head_op14": VOCAB_HEAD_OP14_CYCLES,
            "total_non_attention_decode": NON_ATTN_DECODE_CYCLES,
        },
        "contexts": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ver = sub.add_parser("verify-a53")
    p_ver.add_argument("cases_dir", type=Path)
    p_ver.add_argument("--gold-ext", default=".gold")

    p_gen = sub.add_parser("generate-tests")
    p_gen.add_argument("out_dir", type=Path)
    p_gen.add_argument("--seed", type=int, default=4516503)

    p_e2e = sub.add_parser("estimate-e2e")
    p_e2e.add_argument("--clock-mhz", type=float, default=125.0)

    args = parser.parse_args()
    if args.cmd == "verify-a53":
        res = verify_panel(args.cases_dir.resolve(), args.gold_ext)
        print(json.dumps(res, indent=2))
        if res["mismatches"]:
            raise SystemExit(1)
    elif args.cmd == "generate-tests":
        print(json.dumps(generate_tests(args.out_dir.resolve(), args.seed), indent=2))
    elif args.cmd == "estimate-e2e":
        print(json.dumps(estimate_e2e(args.clock_mhz), indent=2))


if __name__ == "__main__":
    main()
