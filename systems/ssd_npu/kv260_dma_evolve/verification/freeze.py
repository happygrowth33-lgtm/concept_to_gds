#!/usr/bin/env python3
"""Freeze compact writeback workloads from immutable physical PFL1 Q40 captures."""

import argparse
import hashlib
import json
from pathlib import Path
import struct

MODEL_SHA = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
ROWS = 4096
ROW_BYTES = 680
ACT_STRIDE = 688
TILE = struct.Struct("<4I")
OFFSETS = (187923648, 189318848)
TRACE_SHA = {
    "short": "5263d21f04c498084aa974fce2e8bd4de7f6064c28051471df202a67b6f7b5cd",
    "storage": "d44e50dc7f840498edf1467831f5ad921d753debde39a59104139d9418cccd54",
    "holdout": "0aab746488f3c38984a91fe7e9f51f4b37e7cad0cac7c8f07cb9941544a9ee4b",
}
CASES = (
    ("short_b6", "short", 0, (0, 715, 2047, 2048, 3453, 4095)),
    ("storage_b8", "storage", 0, (0, 715, 2047, 2048, 3453, 4095)),
    ("storage_tail_b4", "storage", 24, (0, 715, 2047, 2048, 3453, 4095)),
    ("holdout_tail_b3_odd", "holdout", 16, (715, 2048, 3453)),
    ("short_b1_odd", "short", 0, (715, 2048, 3453), 1),
)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_trace(path, prompt):
    require(sha(path) == TRACE_SHA[prompt], f"{prompt}: wrong immutable physical source")
    offset = 0
    raw = path.read_bytes()
    data = {}
    next_position = 0
    while offset < len(raw):
        magic, start, b, nrows = TILE.unpack_from(raw, offset)
        require(magic == 0x314C4650 and start == next_position and 1 <= b <= 8 and nrows == ROWS,
                "Wrong PFL1 tile boundary")
        offset += TILE.size
        act = raw[offset:offset + b * ROW_BYTES]
        offset += b * ROW_BYTES
        scores = raw[offset:offset + nrows * b * 8]
        offset += nrows * b * 8
        require(offset <= len(raw), "Truncated physical capture")
        data[start] = b, act, scores
        next_position += b
    require(next_position == {"short": 6, "storage": 28, "holdout": 19}[prompt],
            "Wrong physical trace length")
    return data


def weights(gguf, chosen_rows):
    data = bytearray()
    for row in chosen_rows:
        role, index = divmod(row, ROWS // 2)
        gguf.seek(OFFSETS[role] + index * ROW_BYTES)
        vals = gguf.read(ROW_BYTES)
        require(len(vals) == ROW_BYTES, "Truncated pinned matrix")
        data.extend(vals)
    return bytes(data)


def lane_text(data, width, poison=0):
    """Convert little-endian DDR byte order to hexadecimal simulator beats."""
    return "".join(f"{int.from_bytes(data[start:start+width].ljust(width,bytes([poison])), 'little'):0{2*width}x}\n"
                   for start in range(0, len(data), width))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("board_model_archive", type=Path)
    p.add_argument("model", type=Path)
    p.add_argument("new_vectors", type=Path)
    p.add_argument("--full", action="store_true", help="Also freeze the full 4,096-row B8 storage tile")
    args = p.parse_args()
    require(sha(args.model) == MODEL_SHA, "Wrong pinned GGUF")
    snapshots = {key: read_trace(args.board_model_archive / f"{key}.trace", key) for key in TRACE_SHA}
    args.new_vectors.mkdir()
    results = []
    cases = CASES + (("storage_full_b8", "storage", 0, tuple(range(ROWS))),) if args.full else CASES
    with args.model.open("rb") as gguf:
        for name, pmt, start, rows, *clip in cases:
            b_source, act, full = snapshots[pmt][start]
            b = clip[0] if clip else b_source
            choice = args.new_vectors / name
            choice.mkdir()
            data = b"".join(act[t*ROW_BYTES:(t+1)*ROW_BYTES] + bytes(ACT_STRIDE-ROW_BYTES) for t in range(b))
            data += weights(gguf, rows)
            data += bytes(-len(data) % 16)
            ordered = bytearray()
            for row in rows:
                begin = row * b_source * 8
                ordered.extend(full[begin:begin+b*8])
            saved = [(choice / "input.bin", data), (choice / "result.i64le", bytes(ordered))]
            values = [x for (x,) in struct.iter_unpack("<q", ordered)]
            require(min(values) < 0 < max(values) and
                    (len(rows) == ROWS or len(set(values)) == len(values)),
                    f"{name}: need distinct signed values to catch reorder")
            for path, payload in saved:
                path.write_bytes(payload)
            (choice / "input.hex").write_text(lane_text(data, 16))
            (choice / "result.hex").write_text(lane_text(ordered, 8))
            results.append({"case": name, "source": pmt, "first_position": start, "batch": b,
                            "source_rows": rows, "rows": len(rows), "signed_q40_count": len(values),
                            "input_bytes": len(data), "result_bytes": len(ordered),
                            "input_beats": len(data)//16, "write_data_beats": (len(ordered)+15)//16,
                            "last_wstrb": "ffff" if len(ordered) % 16 == 0 else "00ff",
                            "input_sha256": digest(data), "result_sha256": digest(ordered)})
    manifest = {"scope": "Read-only golden vectors derived from exact KV260 physical PFL1 qualification",
                "model_sha256": MODEL_SHA, "physical_trace_sha256": TRACE_SHA,
                "output_layout": "signed 64-bit little-endian Q40 in compact row-major order",
                "cases": results}
    (args.new_vectors / "manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
