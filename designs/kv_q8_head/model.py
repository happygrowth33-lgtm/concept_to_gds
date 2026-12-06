"""Integer reference for kv_q8_block and kv_q8_head_tile, and directed vectors.

The model follows spec.md, not the RTL pipeline. `python3 model.py` prints the
vector file for tb/kv_q8_head_tb.v.
"""
import random
import struct
import sys

BLOCKS = 20
ROW_BYTES = BLOCKS * 34
TOP = 4
MASK64 = (1 << 64) - 1


def signed8(value):
    return value - 256 if value >= 128 else value


def partials(weights, activations):
    """Four exact sums. Lane i belongs to partial (i % 8) // 2."""
    sums = [0, 0, 0, 0]
    for i in range(32):
        sums[(i % 8) // 2] += signed8(weights[i]) * signed8(activations[i])
    return sums


def half_decode(bits):
    """float16 bits -> (special, negative, exponent, mantissa); value = m * 2^(e - 25)."""
    exponent = (bits >> 10) & 31
    fraction = bits & 1023
    if exponent == 0:
        return False, bool(bits >> 15), 1, fraction
    return exponent == 31, bool(bits >> 15), exponent, 1024 | fraction


def split_row(row):
    assert len(row) == ROW_BYTES
    return [(struct.unpack_from("<H", row, 34 * b)[0], row[34 * b + 2:34 * b + 34]) for b in range(BLOCKS)]


def tile(activation, weights, rows, row_base=0):
    """Expected tile outputs for one command."""
    act = split_row(activation[:ROW_BYTES])
    flags = 0
    best = []            # (value, index), best first
    checksum = 0
    for r in range(rows):
        acc = 0
        for b, (wscale, wq) in enumerate(split_row(weights[r * ROW_BYTES:(r + 1) * ROW_BYTES])):
            xscale, xq = act[b]
            ws, wn, we, wm = half_decode(wscale)
            xs, xn, xe, xm = half_decode(xscale)
            if ws or xs:
                flags |= 2
            product = sum(partials(wq, xq)) * wm * xm
            if wn != xn:
                product = -product
            term = (product << (we + xe)) >> 10           # floor to LSB 2^-40
            if not -(1 << 63) <= term < (1 << 63):
                flags |= 1
                term = ((term + (1 << 63)) & MASK64) - (1 << 63)
            acc += term
            if not -(1 << 63) <= acc < (1 << 63):
                flags |= 1
                acc = ((acc + (1 << 63)) & MASK64) - (1 << 63)
        checksum = (checksum + acc) & MASK64
        place = len(best)
        for k, (value, _) in enumerate(best):
            if acc > value:
                place = k
                break
        best.insert(place, (acc, (row_base + r) & 0xffffffff))
        del best[TOP:]
    return {"top": best, "flags": flags, "rows_done": rows, "checksum": checksum}


def half_bits(value):
    return struct.unpack("<H", struct.pack("<e", value))[0]


def random_row(rng, scales):
    row = bytearray()
    for _ in range(BLOCKS):
        row += struct.pack("<H", rng.choice(scales)(rng))
        row += bytes(rng.randrange(256) for _ in range(32))
    return bytes(row)


def stream(activation, weights):
    data = activation + bytes(8) + weights
    data += bytes(-len(data) % 16)
    return [data[i:i + 16] for i in range(0, len(data), 16)]


def vectors(seed=20261206):
    rng = random.Random(seed)
    lines = []
    extremes = [bytes([0x80] * 32), bytes([0x7f] * 32), bytes(32), bytes(range(32)),
                bytes([0x80, 0x7f] * 16)]
    cases = [(w, a) for w in extremes for a in extremes]
    cases += [(bytes(rng.randrange(256) for _ in range(32)), bytes(rng.randrange(256) for _ in range(32)))
              for _ in range(200)]
    for weights, acts in cases:
        sums = partials(weights, acts)
        packed = b"".join(struct.pack("<i", s) for s in sums)
        lines.append("B %s %s %s" % (weights[::-1].hex(), acts[::-1].hex(), packed[::-1].hex()))

    ordinary = [lambda r: half_bits(r.uniform(1e-4, 2e-2))]
    wide = ordinary + [lambda r: r.randrange(1, 1024),             # subnormal
                       lambda r: 0,                                # zero
                       lambda r: half_bits(-r.uniform(1e-4, 1e-2)),  # negative
                       lambda r: half_bits(r.uniform(0.5, 4.0))]
    huge = [lambda r: half_bits(r.uniform(2000.0, 60000.0))]
    special = ordinary + [lambda r: 0x7c00, lambda r: 0x7e01]
    plans = [(1, ordinary, ordinary, 0, 0), (2, ordinary, ordinary, 0, 1), (7, ordinary, ordinary, 1000, 0),
             (0, ordinary, ordinary, 5, 0), (9, wide, wide, 262135, 1), (5, huge, huge, 0, 0),
             (6, special, ordinary, 0, 1), (6, ordinary, special, 7, 0), (33, wide, ordinary, 131072, 1),
             (12, ordinary, wide, 0xfffffffa, 0)]
    for rows, wscales, xscales, base, stall in plans:
        activation = random_row(rng, xscales)
        weights = b"".join(random_row(rng, wscales) for _ in range(rows))
        lines += tile_case(activation, weights, rows, base, stall)
    # Equal rows: the earliest must stay first, later equal rows fill in order.
    activation = random_row(rng, ordinary)
    row = random_row(rng, ordinary)
    other = random_row(rng, ordinary)
    lines += tile_case(activation, row + other + row + row + other + row + row, 7, 40, 1)
    return lines


def tile_case(activation, weights, rows, base, stall):
    expected = tile(activation, weights, rows, base)
    beats = stream(activation, weights)
    lines = ["T %d %x %d %d" % (rows, base, len(beats), stall)]
    lines += ["D %s" % beat[::-1].hex() for beat in beats]
    top = expected["top"] + [(0, 0)] * (TOP - len(expected["top"]))
    valid = (1 << len(expected["top"])) - 1
    lines.append("E %x %s %s %x %x %016x" % (
        valid, "".join("%08x" % index for _, index in reversed(top)),
        "".join("%016x" % (value & MASK64) for value, _ in reversed(top)),
        expected["flags"], expected["rows_done"], expected["checksum"]))
    return lines


if __name__ == "__main__":
    sys.stdout.write("\n".join(vectors()) + "\n")
