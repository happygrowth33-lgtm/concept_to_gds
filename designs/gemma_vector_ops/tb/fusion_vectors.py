"""Stress vectors for RoPE and softmax-denominator contraction (VEC-04).

Every expected word is computed here with exact rational arithmetic and one
explicit round-to-nearest-even step per IEEE operation. Nothing is taken from
the RTL, HardFloat, or a host floating-point multiply-add.

RoPE candidates (p0=x0*c, p1=x1*s, p2=x0*s, p3=x1*c are rounded products):
  0  p0-p1                p2+p3                unfused
  1  fma(x0,c,-p1)        fma(x0,s,p3)         board library, x0 product fused
  2  fma(x0,c,-p1)        fma(x1,c,p2)
  3  fma(-x1,s,p0)        fma(x0,s,p3)
  4  fma(-x1,s,p0)        fma(x1,c,p2)         x1 product fused
Denominator candidates: fused fma(S,ms,vs) and unfused round(S*ms)+vs.
"""
import argparse
import math
import random
import struct
from fractions import Fraction
from pathlib import Path

INF = 0x7F800000
TAGS = ("realistic", "cancellation", "signed_zero", "range_edge")


def bits(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def value(word):
    """Exact value of a finite binary32 word."""
    exponent, fraction = (word >> 23) & 0xFF, word & 0x7FFFFF
    assert exponent != 0xFF
    magnitude = (Fraction(fraction, 1 << 149) if exponent == 0 else
                 Fraction((1 << 23) | fraction) * Fraction(2) ** (exponent - 150))
    return -magnitude if word >> 31 else magnitude


def is_zero(word):
    return word & 0x7FFFFFFF == 0


def round_nearest_even(exact):
    """Nonzero rational to binary32; the sign survives underflow to zero."""
    sign, magnitude = (1 << 31 if exact < 0 else 0), abs(exact)
    exponent = magnitude.numerator.bit_length() - magnitude.denominator.bit_length()
    if Fraction(2) ** exponent > magnitude:
        exponent -= 1
    exponent = max(exponent, -126)
    scaled = magnitude / Fraction(2) ** (exponent - 23)
    whole, rest = divmod(scaled.numerator, scaled.denominator)
    twice = 2 * rest
    if twice > scaled.denominator or (twice == scaled.denominator and whole & 1):
        whole += 1
    if whole == 1 << 24:
        whole, exponent = 1 << 23, exponent + 1
    if exponent > 127:
        return sign | INF
    if whole < 1 << 23:
        return sign | whole
    return sign | ((exponent + 127) << 23) | (whole & 0x7FFFFF)


def zero_sum(sign_a, sign_b):
    return 1 << 31 if sign_a and sign_b else 0


def neg(word):
    return word ^ (1 << 31)


def mul(a, b):
    sign = (a ^ b) & (1 << 31)
    return sign if is_zero(a) or is_zero(b) else round_nearest_even(value(a) * value(b))


def add(a, b):
    infinite = [w for w in (a, b) if w & 0x7FFFFFFF == INF]
    if infinite:
        assert len(set(infinite)) == 1
        return infinite[0]
    exact = value(a) + value(b)
    if exact:
        return round_nearest_even(exact)
    return zero_sum(a >> 31, b >> 31) if is_zero(a) and is_zero(b) else 0


def fma(a, b, c):
    if c & 0x7FFFFFFF == INF:
        return c
    product = value(a) * value(b)
    exact = product + value(c)
    if exact:
        return round_nearest_even(exact)
    return zero_sum((a ^ b) >> 31, c >> 31) if product == 0 else 0


def rope_candidates(x0, x1, c, s):
    p0, p1, p2, p3 = mul(x0, c), mul(x1, s), mul(x0, s), mul(x1, c)
    low_x0, high_x0 = fma(x0, c, neg(p1)), fma(x0, s, p3)
    low_x1, high_x1 = fma(neg(x1), s, p0), fma(x1, c, p2)
    return [(add(p0, neg(p1)), add(p2, p3)), (low_x0, high_x0), (low_x0, high_x1),
            (low_x1, high_x0), (low_x1, high_x1)]


def self_check():
    """The rounding model against host binary32 conversion, and known fused cases."""
    rng = random.Random(7)
    for _ in range(20000):
        a = bits(rng.uniform(-4, 4) * 2.0 ** rng.randint(-70, 60))
        b = bits(rng.uniform(-4, 4) * 2.0 ** rng.randint(-70, 60))
        fa, fb = (struct.unpack("<f", struct.pack("<I", w))[0] for w in (a, b))
        assert mul(a, b) == bits(fa * fb) and add(a, b) == bits(fa + fb)
    one, eps = bits(1.0), bits(2.0 ** -23)
    up, down = bits(1 + 2.0 ** -23), bits(1 - 2.0 ** -23)
    assert mul(up, down) == one                               # product rounds to 1
    assert add(mul(up, down), neg(one)) == 0                  # unfused loses the tail
    assert fma(up, down, neg(one)) == bits(-2.0 ** -46)       # fused keeps it
    assert fma(bits(-1e-30), bits(1e-30), 0) == 1 << 31       # underflow keeps the sign
    assert add(mul(bits(-1e-30), bits(1e-30)), 0) == 0        # unfused: -0 + +0 = +0
    assert fma(one, eps, neg(eps)) == 0                       # exact cancellation is +0
    assert fma(1 << 31, one, 1 << 31) == 1 << 31 and fma(1 << 31, one, 0) == 0


def rope_pairs(rng):
    """Ten 128-pair commands: (tag, x0, x1, cos, sin)."""
    commands = []
    for index in range(4):                                    # model-like values and angles
        base, pairs = (1_000_000.0 if index & 1 else 10_000.0), []
        position = rng.randint(1, 2047)
        for i in range(128):
            theta = position * base ** (-i / 128)
            pairs.append((0, bits(rng.gauss(0, 3)), bits(rng.gauss(0, 3)),
                          bits(math.cos(theta)), bits(math.sin(theta))))
        commands.append(pairs)
    for index in range(3):                                    # one output nearly cancels
        pairs = []
        for i in range(128):
            theta = rng.uniform(0.05, 1.5) + rng.choice((0, math.pi / 2, math.pi, -math.pi / 2))
            c, s = bits(math.cos(theta)), bits(math.sin(theta))
            x0 = bits(rng.uniform(-8, 8) * 2.0 ** rng.randint(-20, 20))
            ratio = value(x0) * (value(c) / value(s) if i & 1 else -value(s) / value(c))
            x1 = (round_nearest_even(ratio) + rng.randint(-2, 2)) & 0xFFFFFFFF
            pairs.append((1, x0, x1, c, s))
        commands.append(pairs)
    zero, one, tiny, small = 0, bits(1.0), bits(1e-30), bits(2.0 ** -75)
    signed = lambda words: [w ^ sign for w in words for sign in (0, 1 << 31)]
    operands = signed([zero, tiny, small, one, bits(5.0)])
    coefficients = [(one, zero), (one, neg(zero)), (neg(one), zero), (zero, one), (neg(zero), neg(one)),
                    (one, tiny), (tiny, one), (tiny, tiny), (neg(tiny), tiny), (small, neg(small)),
                    (bits(math.cos(1.0)), bits(math.sin(1.0))), (zero, zero), (neg(zero), zero)]
    grid = [(2, x0, x1, c, s) for c, s in coefficients for x0 in operands for x1 in operands]
    rng.shuffle(grid)
    commands += [grid[:128], grid[128:256]]
    top, edge = bits(1.5 * 2.0 ** 127), []
    for i in range(128):
        kind = i % 4
        if kind == 0:      # x0*c overflows as a separate product, the fused sum is finite
            edge.append((3, top, bits(rng.uniform(1.2, 1.4) * 2.0 ** 127), bits(1.5), bits(1.0)))
        elif kind == 1:    # subnormal results
            edge.append((3, rng.getrandbits(23) | 1, rng.getrandbits(23) | (rng.getrandbits(1) << 31),
                         bits(rng.uniform(-1, 1)), bits(rng.uniform(-1, 1))))
        elif kind == 2:    # products straddle the smallest normal
            edge.append((3, bits(rng.uniform(1, 2) * 2.0 ** -100), bits(rng.uniform(-2, -1) * 2.0 ** -100),
                         bits(rng.uniform(1, 2) * 2.0 ** -26), bits(rng.uniform(1, 2) * 2.0 ** -26)))
        else:              # arbitrary finite mantissas, wide exponents
            edge.append((3,) + tuple((rng.getrandbits(1) << 31) | (rng.randint(60, 190) << 23) |
                                     rng.getrandbits(23) for _ in range(4)))
    commands.append(edge)
    return commands


def write_rope(out, rng):
    commands = rope_pairs(rng)
    stimulus, expected, tags = [], [], []
    differ = {tag: [0] * 5 for tag in range(4)}
    sign_only = [0] * 5
    for pairs in commands:
        assert len(pairs) == 128
        results = [rope_candidates(x0, x1, c, s) for _, x0, x1, c, s in pairs]
        for half in range(2):
            for (tag, x0, x1, c, s), result in zip(pairs, results):
                noise = (rng.getrandbits(32), rng.getrandbits(32))     # ignored by the contract
                stimulus.append((x1,) + noise if half else (x0, c, s))
                words = [candidate[half] for candidate in result]
                expected.append(words)
                tags.append(tag)
                for k in range(5):
                    differ[tag][k] += words[k] != words[1]
                    sign_only[k] += tag == 2 and (words[k] ^ words[1]) == 1 << 31 and is_zero(words[1])
    for tag in range(4):
        assert all(differ[tag][k] for k in (0, 2, 3, 4)), (TAGS[tag], differ[tag])
    assert sign_only[0] and sign_only[4], sign_only
    (out / "rope_in.hex").write_text("".join("%08x%08x%08x\n" % row for row in stimulus))
    (out / "rope_expected.hex").write_text("".join("%08x%08x%08x%08x%08x\n" % tuple(row) for row in expected))
    (out / "rope_tag.hex").write_text("".join("%x\n" % tag for tag in tags))
    return len(commands), differ, sign_only


def write_denominator(out, rng):
    rows = []
    def emit(tag, first, mass, ms, vs):
        fused = fma(0 if first else mass, ms, vs)
        unfused = add(mul(0 if first else mass, ms), vs)
        rows.append((tag, first, mass, ms, vs, fused, unfused))
    one = bits(1.0)
    for _ in range(2000):                                     # new maximum: S*exp(old-new)+1
        emit(0, 0, bits(rng.uniform(1, 2) * 2.0 ** rng.randint(0, 9)), bits(math.exp(-rng.uniform(0, 12))), one)
    for _ in range(150):                                      # no new maximum: S*1+exp(s-max)
        emit(1, 0, bits(rng.uniform(1, 2) * 2.0 ** rng.randint(0, 9)), one, bits(math.exp(-rng.uniform(0, 30))))
    for _ in range(50):                                       # first key ignores the stale sum
        emit(2, 1, rng.getrandbits(31) % INF, 0, one)
    tiny = bits(1e-30)
    for mass in (0, 1 << 31, tiny, neg(tiny), one, neg(one)):  # datapath sign-of-zero rules
        for ms in (0, 1 << 31, tiny, neg(tiny), one):
            for vs in (0, 1 << 31, one):
                emit(3, 0, mass, ms, vs)
    count = lambda tag: sum(r[5] != r[6] for r in rows if r[0] == tag)
    assert count(0) and count(3) and not count(1) and not count(2)
    assert any(r[0] == 3 and (r[5] ^ r[6]) == 1 << 31 and is_zero(r[5]) for r in rows)
    (out / "denominator.hex").write_text("".join("%x%x%08x%08x%08x%08x%08x\n" % row for row in rows))
    return len(rows), [count(tag) for tag in range(4)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path)
    parser.add_argument("--seed", type=int, default=20261208)
    args = parser.parse_args()
    self_check()
    rng = random.Random(args.seed)
    commands, differ, sign_only = write_rope(args.output, rng)
    rows, denominator = write_denominator(args.output, rng)
    (args.output / "counts.vh").write_text(
        "localparam ROPE_COMMANDS=%d, DENOMINATOR_ROWS=%d;\n" % (commands, rows))
    for tag, name in enumerate(TAGS):
        print("model rope %-12s outputs differing from candidate 1: c0=%d c2=%d c3=%d c4=%d" %
              (name, differ[tag][0], differ[tag][2], differ[tag][3], differ[tag][4]))
    print("model rope sign-of-zero-only differences: c0=%d c4=%d" % (sign_only[0], sign_only[4]))
    print("model denominator fused!=unfused: raise=%d hold=%d first=%d signed_zero=%d of %d" %
          (*denominator, rows))
