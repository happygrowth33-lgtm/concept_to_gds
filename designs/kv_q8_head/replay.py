"""Real-data expectations for kv_q8_head_tile.

    python3 replay.py MODEL.gguf CAPTURE_DIR OUT_DIR

Reads token_embd.weight from the GGUF and the head inputs and float32 logits
that capture.cpp recorded from llama.cpp. Writes one 680-byte quantized
activation per head call and expected.json with the tile outputs for the two
row spans, the certificate radius and the llama.cpp comparison. Needs numpy.
"""
import json
import struct
import sys
from pathlib import Path

import numpy as np

import model as reference

Q8 = np.dtype([("d", "<u2"), ("qs", "i1", 32)])
F32 = np.float32
TILES = 2
FIXED_ERROR = 20          # one floor per block, 20 blocks


def read_gguf(path):
    data = np.memmap(path, dtype=np.uint8, mode="r")
    pos = 0

    def take(fmt):
        nonlocal pos
        value = struct.unpack_from(fmt, data, pos)
        pos += struct.calcsize(fmt)
        return value[0] if len(value) == 1 else value

    def string():
        nonlocal pos
        size = take("<Q")
        pos += size
        return bytes(data[pos - size:pos]).decode("utf-8", "replace")

    scalar = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}

    def value(kind):
        if kind == 8:
            return string()
        if kind == 9:
            inner, count = take("<I"), take("<Q")
            for _ in range(count):
                value(inner)
            return None
        return take(scalar[kind])

    magic, version, tensor_count, kv_count = take("<4sIQQ")
    assert magic == b"GGUF" and version == 3
    meta = {}
    for _ in range(kv_count):
        key = string()
        meta[key] = value(take("<I"))
    tensors = {}
    for _ in range(tensor_count):
        name = string()
        dims = [take("<Q") for _ in range(take("<I"))]
        tensors[name] = (dims, take("<I"), take("<Q"))
    align = meta.get("general.alignment") or 32
    base = (pos + align - 1) // align * align
    dims, kind, offset = tensors["token_embd.weight"]
    assert kind == 8 and dims[0] == 640
    return data, base + offset, dims[1]


def quantize(x):
    """quantize_row_q8_0 as built for the board; returns the 680-byte Q8_0 row."""
    blocks = x.reshape(20, 32).astype(F32)
    d = np.abs(blocks).max(axis=1) / F32(127)
    inverse = np.where(d != 0, F32(1) / np.where(d != 0, d, F32(1)), F32(0)).astype(F32)
    qs = np.rint(blocks * inverse[:, None]).astype(np.int8)
    row = np.zeros(20, dtype=Q8)
    row["d"] = d.astype(np.float16).view(np.uint16)
    row["qs"] = qs
    return row.tobytes()


def decode(bits):
    bits = bits.astype(np.int64)
    exponent = (bits >> 10) & 31
    fraction = bits & 1023
    mantissa = np.where(exponent == 0, fraction, 1024 | fraction)
    return exponent == 31, (bits >> 15) != 0, np.where(exponent == 0, 1, exponent), mantissa


def tile_values(weights, activation, chunk=16384):
    """Fixed-point value of every row, LSB 2^-40, as int64."""
    act = np.frombuffer(activation, dtype=Q8)
    xs, xn, xe, xm = decode(act["d"])
    xq = act["qs"].astype(np.int32)
    out = np.empty(weights.shape[0], dtype=np.int64)
    special = bool(xs.any())
    for start in range(0, weights.shape[0], chunk):
        part = weights[start:start + chunk]
        ws, wn, we, wm = decode(part["d"])
        special |= bool(ws.any())
        dot = (part["qs"].astype(np.int32) * xq[None]).sum(axis=2, dtype=np.int64)
        product = dot * wm * xm[None]
        product = np.where(wn ^ xn[None], -product, product)
        shift = we + xe[None] - 10
        assert shift.max() <= 20, "left shift would leave int64; use model.tile for this span"
        term = np.where(shift >= 0, product << np.maximum(shift, 0), product >> np.maximum(-shift, 0))
        out[start:start + chunk] = term.sum(axis=1)
    return out, special


def best(values, base):
    order = np.lexsort((np.arange(values.size), -values))[:4]
    return [[int(values[i]), int(base + i)] for i in order]


def radius(max_scale_bits, activation):
    """ceil(2^39 * sum_b maxscale_b * |xscale_b|) in exact integers, plus the tile's own error."""
    act = np.frombuffer(activation, dtype=Q8)
    total = 0
    for b in range(20):
        ws, _, we, wm = reference.half_decode(int(max_scale_bits[b]) & 0x7fff)
        xs, _, xe, xm = reference.half_decode(int(act["d"][b]) & 0x7fff)
        if ws or xs:
            return None
        shift = we + xe - 11                      # 2^39 * 2^(we - 25) * 2^(xe - 25)
        product = wm * xm
        total += product << shift if shift >= 0 else -((-product) >> -shift)
    return total + FIXED_ERROR


def main():
    model_path, capture_dir, out_dir = map(Path, sys.argv[1:4])
    out_dir.mkdir(parents=True, exist_ok=True)
    data, offset, rows = read_gguf(model_path)
    weights = data[offset:offset + rows * 680].view(Q8).reshape(rows, 20)
    max_scale = (weights["d"] & 0x7fff).max(axis=0)
    span = rows // TILES
    rng = np.random.default_rng(20261206)
    calls = []
    worst_ratio = 0.0
    for prompt in ("short", "storage"):
        tokens = json.loads((capture_dir / f"{prompt}.json").read_text())["output_ids"]
        raw = np.memmap(capture_dir / f"{prompt}.bin", dtype=np.uint8, mode="r")
        pos = step = 0
        while pos < raw.size:
            name = bytes(raw[pos:pos + 64]).split(b"\0")[0].decode()
            _, k, columns, out_rows, out_columns = struct.unpack_from("<5i", raw, pos + 64)
            pos += 84
            x = raw[pos:pos + 4 * k * columns].view(F32)
            pos += 4 * k * columns
            logits = raw[pos:pos + 4 * out_rows * out_columns].view(F32)
            pos += 4 * out_rows * out_columns
            if name != "token_embd.weight":
                continue
            assert columns == 1 and out_rows == rows
            activation = quantize(x)
            label = f"{prompt}-{step:02d}"
            (out_dir / f"{label}.act").write_bytes(activation)
            values, special = tile_values(weights, activation)

            # The vectorised model must equal the plain-integer reference.
            sample = np.unique(np.concatenate([rng.integers(0, rows, 24), np.argsort(values)[-8:]]))
            for r in sample:
                expect = reference.tile(activation, weights[r].tobytes(), 1)
                assert expect["top"][0][0] == int(values[r]) and expect["flags"] == 0

            limit = radius(max_scale, activation)
            error = np.abs(values.astype(np.float64) - logits.astype(np.float64) * 2.0 ** 40)
            worst_ratio = max(worst_ratio, float(error.max()) / limit)
            merged = best(values, 0)
            separation = merged[0][0] - merged[1][0]
            certified = (not special) and separation > 2 * limit
            order = np.lexsort((np.arange(rows), -logits))
            calls.append({
                "label": label, "expected_token": tokens[step], "llama_argmax": int(np.argmax(logits)),
                "llama_margin": float(logits[order[0]] - logits[order[1]]),
                "radius_q40": int(limit), "separation_q40": int(separation), "certified": bool(certified),
                "certified_token": merged[0][1] if certified else None,
                "max_abs_error_q40": float(error.max()), "enclosed": bool((error <= limit).all()),
                "special": special,
                "tiles": [{"first_row": t * span, "rows": span, "flags": 2 if special else 0,
                           "rows_done": span, "beats_in": 43 + span * 680 // 16,
                           "checksum": int(values[t * span:(t + 1) * span].astype(np.uint64).sum(dtype=np.uint64)),
                           "top": best(values[t * span:(t + 1) * span], t * span)} for t in range(TILES)],
            })
            step += 1
    summary = {
        "calls": len(calls), "rows": rows, "tensor_offset": int(offset),
        "max_scale_bits": [int(v) for v in max_scale],
        "all_rows_enclosed": all(c["enclosed"] for c in calls),
        "worst_error_over_radius": worst_ratio,
        "certified": sum(c["certified"] for c in calls),
        "certified_token_equals_expected": sum(c["certified"] and c["certified_token"] == c["expected_token"]
                                               for c in calls),
        "llama_argmax_equals_expected": sum(c["llama_argmax"] == c["expected_token"] for c in calls),
        "min_separation_over_two_radius": min(c["separation_q40"] / (2 * c["radius_q40"]) for c in calls),
        "min_separation": min(c["separation_q40"] for c in calls) / 2.0 ** 40,
        "max_radius": max(c["radius_q40"] for c in calls) / 2.0 ** 40,
    }
    (out_dir / "expected.json").write_text(json.dumps({"summary": summary, "calls": calls}, indent=1) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
