"""Obtain two real, independently dequantized rows from the pinned GGUF."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct


def write_words(path, records):
    path.write_text("".join(record[::-1].hex()+"\n" for record in records))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("gguf", type=Path)
    p.add_argument("manifest", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    manifest = json.loads(args.manifest.read_text())
    tensor = next(item for item in manifest["tensors"] if item["name"] == "token_embd.weight")
    if tensor["shape"] != [640,262144] or tensor["type"] != "Q8_0":
        raise ValueError("wrong head tensor")
    gamma = next(item for item in manifest["tensors"] if item["name"] == "blk.0.attn_norm.weight")
    with args.gguf.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != manifest["model_sha256"]:
            raise ValueError("wrong GGUF")
        f.seek(gamma["source_offset"])
        gamma_bytes = f.read(2560)
        coeff = struct.unpack("<640f", gamma_bytes)
        write_words(args.out/"gamma.hex", [gamma_bytes[j:j+16] for j in range(0,2560,16)])
        (args.out/"gamma-addr.hex").write_text(f"{0x09000000 + gamma['offset']:08x}\n")
        def f32(x):
            return struct.unpack("<f", struct.pack("<f", x))[0]
        sqrt640 = struct.unpack("<f", bytes.fromhex("c262ca41"))[0]
        for i, token in enumerate((2, 9079)):
            shift = token*680 % 16
            f.seek(tensor["source_offset"] + token*680 - shift)
            natural = f.read(688)
            row = natural[shift:shift+680]
            result = bytearray()
            for pos in range(0, len(row), 34):
                scale, *codes = struct.unpack_from("<e32b", row, pos)
                result.extend(struct.pack("<32f", *(scale*code for code in codes)))
            write_words(args.out/f"embedding-{i}.hex", [natural[j:j+16] for j in range(0,688,16)])
            write_words(args.out/f"fp32-{i}.hex", [result[j:j+16] for j in range(0,2560,16)])
            scaled = [f32(x*sqrt640) for x in struct.unpack("<640f", result)]
            mean = f32(sum(f32(x*x) for x in scaled)/640)
            gain = f32(1/f32(math.sqrt(f32(mean+f32(1e-6)))))
            normalized = [f32(f32(x*gain)*w) for x,w in zip(scaled,coeff)]
            for label, values in (("scaled",scaled),("normalized",normalized)):
                bits = struct.pack("<640f", *values)
                write_words(args.out/f"{label}-{i}.hex", [bits[j:j+16] for j in range(0,2560,16)])
            packed = bytearray()
            for start in range(0,640,32):
                group = normalized[start:start+32]
                scale = f32(max(map(abs, group))/127)
                inverse = f32(1/scale) if scale else 0
                packed.extend(struct.pack("<e32b", scale, *(round(f32(x*inverse)) for x in group)))
            packed.extend(b"\x00" * 8)
            write_words(args.out/f"packed-{i}.hex", [packed[j:j+16] for j in range(0,688,16)])


if __name__ == "__main__":
    main()
