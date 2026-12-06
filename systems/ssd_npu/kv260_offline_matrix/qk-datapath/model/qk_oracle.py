#!/usr/bin/env python3
"""Independent oracle for qk_score_unit (spec.md section 3).

Everything is computed with exact rational arithmetic from the IEEE-754
definitions. No code or constant is shared with the RTL. Standard library
only.
"""
import argparse
import random
import struct
import sys
from fractions import Fraction

TWO = Fraction(2)


def f16_bits(x):
    """float -> binary16 bit pattern, round to nearest even (CPython codec)."""
    return struct.unpack("<H", struct.pack("<e", x))[0]


def f32_round(x):
    """float -> nearest binary32 value, returned as a Python float."""
    return struct.unpack("<f", struct.pack("<f", x))[0]


def f16_decode(bits):
    """binary16 bit pattern -> (exact value, nonfinite flag).

    Exponent 31 is decoded as an ordinary binade (NUM-4) and flagged.
    """
    s = (bits >> 15) & 1
    e = (bits >> 10) & 0x1F
    f = bits & 0x3FF
    if e == 0:
        mag = Fraction(f, 1 << 24)
    else:
        mag = Fraction(1024 + f) * TWO ** (e - 25)
    return (-mag if s else mag), e == 31


def exact_dot(q_bits, k_bits):
    """Exact dot product of two binary16 vectors -> (Fraction, nonfinite)."""
    total = Fraction(0)
    nonfinite = False
    for qb, kb in zip(q_bits, k_bits):
        qv, qn = f16_decode(qb)
        kv, kn = f16_decode(kb)
        total += qv * kv
        nonfinite = nonfinite or qn or kn
    return total, nonfinite


def fp32_rne_bits(x):
    """Exact rational -> binary32 bit pattern, round to nearest even.

    Only zero and the normal range are supported; anything else is a
    contract violation for this unit and raises.
    """
    if x == 0:
        return 0
    sign = 1 if x < 0 else 0
    a = -x if sign else x
    e = a.numerator.bit_length() - a.denominator.bit_length()
    if TWO ** e > a:
        e -= 1
    scaled = a / TWO ** (e - 23)          # in [2^23, 2^24)
    m = scaled.numerator // scaled.denominator
    rem = scaled - m
    half = Fraction(1, 2)
    if rem > half or (rem == half and (m & 1)):
        m += 1
    if m == 1 << 24:
        m = 1 << 23
        e += 1
    if not -126 <= e <= 127:
        raise ValueError("outside binary32 normal range: 2^%d" % e)
    return (sign << 31) | ((e + 127) << 23) | (m - (1 << 23))


def fp32_value(bits):
    """binary32 bit pattern -> exact value."""
    return Fraction(struct.unpack("<f", struct.pack("<I", bits))[0])


def score(q_bits, k_bits, scale_shift=0):
    """One head: -> (binary32 bits, nonfinite flag, exact scaled dot)."""
    dot, nonfinite = exact_dot(q_bits, k_bits)
    scaled = dot / TWO ** scale_shift
    return fp32_rne_bits(scaled), nonfinite, scaled


def selftest():
    fails = 0
    # binary16 decode against the CPython codec, every finite pattern
    for bits in range(1 << 16):
        if (bits >> 10) & 0x1F == 31:
            continue
        ref = struct.unpack("<e", struct.pack("<H", bits))[0]
        val, nonfinite = f16_decode(bits)
        if nonfinite or val != Fraction(ref):
            fails += 1
    # binary32 rounding against the CPython codec. A double is exact here,
    # so the codec performs a single rounding.
    rng = random.Random(1234)
    for _ in range(200000):
        mant = rng.getrandbits(53) | (1 << 52)
        x = mant * 2.0 ** rng.randint(-150, 60)
        if rng.getrandbits(1):
            x = -x
        ref = struct.unpack("<I", struct.pack("<f", x))[0]
        if fp32_rne_bits(Fraction(x)) != ref:
            fails += 1
    # directed ties and carry-out
    directed = [
        (Fraction((1 << 24) + 1), float(1 << 24)),
        (Fraction((1 << 24) + 3), float((1 << 24) + 4)),
        (Fraction((1 << 25) - 1), float(1 << 25)),
        (Fraction(-(1 << 24) - 3), -float((1 << 24) + 4)),
        (Fraction(1, 1 << 48), 2.0 ** -48),
    ]
    for x, want in directed:
        if fp32_rne_bits(x) != struct.unpack("<I", struct.pack("<f", want))[0]:
            fails += 1
    # a sum wider than a double: 2^40 + 2^-48 rounds to 2^40
    if fp32_rne_bits(Fraction(1 << 40) + Fraction(1, 1 << 48)) != \
            struct.unpack("<I", struct.pack("<f", 2.0 ** 40))[0]:
        fails += 1
    print("oracle selftest:", "PASS" if fails == 0 else "FAIL (%d)" % fails)
    return fails


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        sys.exit(1 if selftest() else 0)
    ap.print_help()


if __name__ == "__main__":
    main()
