"""Pack PFL1 B=8 R=3 bursts and calculate independent Q24.40 scalar results."""
import argparse
import hashlib
import random
import struct
from fractions import Fraction
from pathlib import Path

ROW_BYTES = 680
ROW_IDS = (0, 2048, 2049)
BATCH = 8


def dot_q40(a, w):
    value = 0
    for pos in range(0, ROW_BYTES, 34):
        ascale, *av = struct.unpack_from("<e32b", a, pos)
        wscale, *wv = struct.unpack_from("<e32b", w, pos)
        term = Fraction(ascale) * Fraction(wscale) * sum(x*y for x, y in zip(av, wv)) * 2**40
        value += term.numerator // term.denominator
    assert -(2**63) <= value < 2**63
    return value


def fixed_rows(n, rng):
    def block():
        scale = rng.choice([0.0244140625, -0.01953125, 0.00103759765625, -0.000213623046875])
        return struct.pack("<e32b", scale, *(rng.randrange(-128, 128) for _ in range(32)))
    return [b"".join(block() for _ in range(20)) for _ in range(n)]


def exact_file(path, sha):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"fixture identity mismatch: {path}")
    return data


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    feeds = p.add_mutually_exclusive_group()
    feeds.add_argument("--packed", type=Path, help="physical B8/R3 input.bin and expected.bin directory")
    feeds.add_argument("--capture", type=Path, help="pinned fix3-prefill fixture directory")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.packed:
        payload = (args.packed/"input.bin").read_bytes()
        if len(payload) != 7552:
            raise ValueError("expected exactly 7552 bytes for B8/R3")
        acts = [payload[i*688:i*688 + ROW_BYTES] for i in range(BATCH)]
        weights = [payload[BATCH*688+i*ROW_BYTES:BATCH*688+(i+1)*ROW_BYTES] for i in range(3)]
    elif args.capture:
        x = exact_file(args.capture / "activations.q8", "01bab644abf1808188772ffe6ce6160c5c9f642e3e41693a26de7d3cce7c825a")
        w = exact_file(args.capture / "weights.q8", "41f8ba32c5bdf02ac6dae66aa7c17db6adef4d601f946e9c9e108882854ef9fd")
        acts = [x[i*ROW_BYTES:(i+1)*ROW_BYTES] for i in range(BATCH)]
        weights = [w[i*ROW_BYTES:(i+1)*ROW_BYTES] for i in ROW_IDS]
    else:
        rng = random.Random(260)
        acts, weights = fixed_rows(8, rng), fixed_rows(3, rng)
    if not args.packed:
        payload = b"".join(a + bytes([0xaa])*8 for a in acts) + b"".join(weights) + bytes([0x55])*8
    expected = [dot_q40(a, w) for w in weights for a in acts]
    if args.packed and struct.pack("<24q", *expected) != (args.packed/"expected.bin").read_bytes():
        raise ValueError("independently calculated scalar Q40 differs from the board fixture")
    assert min(expected) < 0 < max(expected)
    assert len(set(x & 0xffffffff for x in expected)) > 1
    assert len(payload) == 7552
    (args.out/"ddr.hex").write_text("".join(f"{int.from_bytes(payload[i:i+16], 'little'):032x}\n" for i in range(0,len(payload),16)))
    (args.out/"q40.hex").write_text("".join(f"{value % 2**64:016x}\n" for value in expected))
    print(f"DDR SHA256 {hashlib.sha256(payload).hexdigest()}")
    print(f"Q40 SHA256 {hashlib.sha256(struct.pack('<24q', *expected)).hexdigest()}")
    print(f"fixture={'captured native Gemma' if args.capture else 'physical packed fixture' if args.packed else 'seeded native-format Q8_0'} B=8 R=3 DDR={len(payload)} bytes Q40={len(expected)}")


if __name__ == "__main__":
    main()
