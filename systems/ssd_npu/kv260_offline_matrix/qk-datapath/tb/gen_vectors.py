#!/usr/bin/env python3
"""Deterministic stimulus and expected results for qk_score_unit_tb.

Expected scores come from model/qk_oracle.py only. Float-origin cases also
record the error against the exact dot product of the unquantized float32
source values (accuracy.json).

All generated data is SYNTHETIC unless --real-q/--real-k are given. Real
files are raw little-endian float32: Q is H*D values (head-major), K is
n*D values.
"""
import argparse
import json
import math
import os
import random
import struct
import sys
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "model"))
import qk_oracle as oracle  # noqa: E402

F16_MAX = 65504.0


def to_f16(values):
    return [oracle.f16_bits(v) for v in values]


def clamp(v):
    return max(-F16_MAX, min(F16_MAX, v))


def directed_cases(d, h):
    one = oracle.f16_bits(1.0)
    vmax = oracle.f16_bits(F16_MAX)
    nmax = oracle.f16_bits(-F16_MAX)
    sub = 0x0001
    cases = []

    def add(name, q, k):
        cases.append({"name": name, "q": q, "k": k, "src": None})

    add("zeros", [[0] * d for _ in range(h)], [0] * d)
    add("ones", [[one] * d for _ in range(h)], [one] * d)
    add("signed_zero_mix", [[0x8000 if (i + j) & 1 else 0 for i in range(d)] for j in range(h)],
        [one if i & 1 else 0x8000 for i in range(d)])
    add("max_finite", [[vmax if j % 2 == 0 else nmax] * d for j in range(h)], [vmax] * d)
    add("min_subnormal", [[sub] * d for _ in range(h)], [sub] * d)

    # huge terms cancel exactly, leaving 2^-48
    k = [vmax if i % 2 == 0 else nmax for i in range(d)]
    k[d - 2] = sub
    k[d - 1] = 0
    q0 = [vmax] * d
    q0[d - 2] = sub
    q1 = list(q0)
    q1[d - 2] = sub | 0x8000
    add("cancel_to_lsb", [q0 if j % 2 == 0 else q1 for j in range(h)], k)

    # RNE ties around 2^24 and mantissa carry-out at 2^25 - 1
    f = oracle.f16_bits
    k = [f(4096.0), one, one, one] + [0] * (d - 4)
    heads = [
        [f(4096.0), one, 0, 0],                 # 2^24 + 1 -> tie, down to even
        [f(4096.0), one, one, one],             # 2^24 + 3 -> tie, up to even
        [f(4096.0), one, one, 0],               # 2^24 + 2 -> exact
        [f(-4096.0), f(-1.0), f(-1.0), f(-1.0)],  # negative tie
    ]
    add("rne_ties", [heads[j % 4] + [0] * (d - 4) for j in range(h)], k)
    heads = [
        [f(8192.0), f(-1.0)],                   # 2^25 - 1 -> carry to 2^25
        [f(-8192.0), one],                      # -(2^25 - 1)
        [f(8192.0), 0],                         # 2^25 exact
        [f(8192.0), one],                       # 2^25 + 1 -> below half, down
    ]
    add("rne_carry", [heads[j % 4] + [0] * (d - 2) for j in range(h)],
        [f(4096.0), one] + [0] * (d - 2))

    # non-finite: Inf in K flags every head; NaN in one Q head flags that head
    k = [one] * d
    k[7] = 0x7C00
    add("k_inf", [[one] * d for _ in range(h)], k)
    q = [[one] * d for _ in range(h)]
    q[h - 2][d - 1] = 0x7E00
    add("q_nan_one_head", q, [one] * d)
    return cases


def random_bit_cases(rng, d, h, count, share):
    """Uniform random finite binary16 patterns: full exponent range."""
    def vec():
        out = []
        while len(out) < d:
            b = rng.getrandbits(16)
            if (b >> 10) & 0x1F != 31:
                out.append(b)
        return out

    cases = []
    for n in range(count):
        q = [vec() for _ in range(h)] if n % share == 0 else None
        cases.append({"name": "random_bits", "q": q, "k": vec(), "src": None})
    return cases


def float_cases(rng, d, h, count, share, dist):
    """Synthetic float32 sources, quantized to binary16 by the generator."""
    def sample():
        if dist == "gauss":
            return [rng.gauss(0.0, 1.0) for _ in range(d)]
        if dist == "qknorm_like":
            v = [rng.gauss(0.0, 1.0) for _ in range(d)]
            rms = math.sqrt(sum(x * x for x in v) / d)
            g = rng.uniform(0.5, 4.0)
            return [g * x / rms for x in v]
        if dist == "wide_dynamic":
            return [clamp(rng.gauss(0.0, 1.0) * 2.0 ** rng.uniform(-12.0, 8.0)) for _ in range(d)]
        raise ValueError(dist)

    cases = []
    qf = None
    for n in range(count):
        new_q = n % share == 0
        if new_q:
            qf = [[oracle.f32_round(x) for x in sample()] for _ in range(h)]
        kf = [oracle.f32_round(x) for x in sample()]
        cases.append({
            "name": dist,
            "q": [to_f16(v) for v in qf] if new_q else None,
            "k": to_f16(kf),
            "src": (qf, kf),
        })
    return cases


def real_cases(q_path, k_path, d, h, limit):
    def load(path):
        with open(path, "rb") as fh:
            raw = fh.read()
        return list(struct.unpack("<%df" % (len(raw) // 4), raw[: len(raw) // 4 * 4]))

    qv = load(q_path)
    kv = load(k_path)
    if len(qv) < h * d or len(kv) < d:
        raise SystemExit("real capture too short")
    qf = [qv[j * d:(j + 1) * d] for j in range(h)]
    n = min(limit, len(kv) // d)
    cases = []
    for t in range(n):
        kf = kv[t * d:(t + 1) * d]
        cases.append({
            "name": "real",
            "q": [to_f16(v) for v in qf] if t == 0 else None,   # OverflowError if out of FP16 range
            "k": to_f16(kf),
            "src": (qf, kf),
        })
    return cases


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--p", type=int, required=True)
    ap.add_argument("--d", type=int, default=256)
    ap.add_argument("--h", type=int, default=4)
    ap.add_argument("--frames", type=int, default=96, help="random frames per group")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--scale-shift", type=int, default=0)
    ap.add_argument("--out", required=True)
    ap.add_argument("--real-q")
    ap.add_argument("--real-k")
    args = ap.parse_args()

    d, h, p = args.d, args.h, args.p
    beats = d // p
    rng = random.Random(args.seed)

    cases = directed_cases(d, h)
    cases += random_bit_cases(rng, d, h, args.frames, 8)
    for dist in ("gauss", "qknorm_like", "wide_dynamic"):
        cases += float_cases(rng, d, h, args.frames // 3, 8, dist)
    if args.real_q and args.real_k:
        cases += real_cases(args.real_q, args.real_k, d, h, args.frames)

    os.makedirs(args.out, exist_ok=True)
    kw_digits = p * 16 // 4
    qw_digits = h * p * 16 // 4
    ew_digits = (h * 32 + h + 3) // 4

    q_lines, k_lines, plan_lines, exp_lines, names = [], [], [], [], []
    acc = {}
    cur_q = None
    for case in cases:
        if case["q"] is not None:
            cur_q = case["q"]
            for b in range(beats):
                word = 0
                for j in range(h):
                    for i in range(p):
                        word |= cur_q[j][b * p + i] << ((j * p + i) * 16)
                q_lines.append("%0*x" % (qw_digits, word))
        plan_lines.append("1" if case["q"] is not None else "0")
        for b in range(beats):
            word = 0
            for i in range(p):
                word |= case["k"][b * p + i] << (i * 16)
            k_lines.append("%0*x" % (kw_digits, word))

        word = 0
        for j in range(h):
            bits, nonfinite, _ = oracle.score(cur_q[j], case["k"], args.scale_shift)
            word |= bits << (32 * j)
            word |= int(nonfinite) << (32 * h + j)
            if case["src"] is not None:
                qf, kf = case["src"]
                ref = sum(Fraction(a) * Fraction(b) for a, b in zip(qf[j], kf))
                ref /= Fraction(2) ** args.scale_shift
                mag = sum(abs(Fraction(a) * Fraction(b)) for a, b in zip(qf[j], kf))
                mag /= Fraction(2) ** args.scale_shift
                err = abs(oracle.fp32_value(bits) - ref)
                rec = acc.setdefault(case["name"], {"n": 0, "max_abs": 0.0, "sum_abs": 0.0,
                                                    "max_rel_to_sum_abs_terms": 0.0})
                rec["n"] += 1
                rec["max_abs"] = max(rec["max_abs"], float(err))
                rec["sum_abs"] += float(err)
                if mag != 0:
                    rec["max_rel_to_sum_abs_terms"] = max(rec["max_rel_to_sum_abs_terms"],
                                                          float(err / mag))
        exp_lines.append("%0*x" % (ew_digits, word))
        names.append(case["name"])

    def dump(name, lines):
        with open(os.path.join(args.out, name), "w") as fh:
            fh.write("\n".join(lines) + "\n")

    dump("q.hex", q_lines)
    dump("k.hex", k_lines)
    dump("plan.hex", plan_lines)
    dump("exp.hex", exp_lines)
    dump("meta.hex", ["%08x" % len(cases), "%08x" % (len(q_lines) // beats)])

    for rec in acc.values():
        rec["mean_abs"] = rec.pop("sum_abs") / rec["n"]
    with open(os.path.join(args.out, "accuracy.json"), "w") as fh:
        json.dump({
            "what": "abs error of the expected binary32 score vs the exact dot product of the "
                    "unquantized float32 source vectors; includes FP16 storage rounding",
            "data": "synthetic except group 'real'",
            "p": p, "d": d, "h": h, "seed": args.seed, "scale_shift": args.scale_shift,
            "groups": acc,
        }, fh, indent=2)
    with open(os.path.join(args.out, "cases.json"), "w") as fh:
        json.dump(names, fh)
    print("wrote %d K frames, %d Q frames to %s" % (len(cases), len(q_lines) // beats, args.out))


if __name__ == "__main__":
    main()
