"""Produce temporary two-port hardware test vectors for the pinned model and board capture."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import struct

MODEL_SHA = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
EMBED_OFFSET = 6527680
ROWS = 8

def score(weights, activations):
    total = 0
    for b in range(20):
        w = struct.unpack_from("<H32b", weights, b * 34)
        a = struct.unpack_from("<H32b", activations, b * 34)
        # Decode both binary16 operands exactly into binary64. Multiplication
        # by this <=20-bit integer dot is exact at this mantissa width.
        ws = struct.unpack("<e", struct.pack("<H", w[0]))[0]
        xs = struct.unpack("<e", struct.pack("<H", a[0]))[0]
        dot = sum(x * y for x, y in zip(w[1:], a[1:]))
        num, den = (ws * xs).as_integer_ratio()
        total += (dot * num * (1 << 40)) // den
    assert -(1 << 63) <= total < (1 << 63)
    return total

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", type=Path)
    p.add_argument("capture_dir", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    captures = json.loads((args.capture_dir / "q8-cases.json").read_text())
    meta = json.loads((args.capture_dir / "measured.json").read_text())
    assert len(captures) == len(meta["calls"]) == 32
    with args.model.open("rb") as weights, args.output.open("x") as out:
        if hashlib.file_digest(weights, "sha256").hexdigest() != MODEL_SHA:
            raise ValueError("wrong GGUF identity")
        for step, case in zip(meta["calls"], captures):
            assert (step["prompt"], step["step"]) == (case["prompt"], case["step"])
            a = base64.b64decode(case["q8"], validate=True)
            assert len(a) == 640
            act = b"".join(struct.pack("<H", v) + a[32*b:32*b+32]
                           for b, v in enumerate(step["activation_scales_f16_bits"]))
            top = [pair[0] for pair in step["q40_top2"]]
            ids = list(dict.fromkeys(top + [13, 42, 1009, 3806, 133031, 8, 2318, 2, 134, 12531,
                                            157, 4318, 1231, 199, 8, 2712, 2311, 92111]))[:2*ROWS]
            assert len(ids) == 2*ROWS
            expected = []
            for i in range(2):
                lane, vals = bytearray(act + bytes(8)), []
                for row_id in ids[i*ROWS:(i+1)*ROWS]:
                    weights.seek(EMBED_OFFSET + row_id * 680)
                    w = weights.read(680)
                    vals.append(score(w, act))
                    lane.extend(w)
                for k in range(0,len(lane),16):
                    print(lane[k:k+16][::-1].hex(), file=out)
                ranked = sorted(range(ROWS), key=lambda r: -vals[r])[:4]
                expected.append(sum(vals) & ((1<<64)-1))
                for r in ranked:
                    expected.extend((i*ROWS+r, vals[r] & ((1<<64)-1)))
            for word in expected:
                print(f"{word:x}", file=out)

if __name__ == "__main__":
    main()
