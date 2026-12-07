#!/usr/bin/env python3
"""Check every returned layer-zero Q40 output against independent packed arithmetic."""

import argparse
import hashlib
import json
from pathlib import Path
import struct

from check_run import batches, require
from numeric import MODEL_SHA, ROW_BYTES, ROWS, WEIGHT_OFFSETS, scores, sha_file, unpack


TILE = struct.Struct("<4I")
MAGIC = 0x314c4650


def audit(path, weights, n):
    signed_q40 = struct.Struct("<q")
    packed = hashlib.sha256()
    output = hashlib.sha256()
    result_count = 0
    with path.open("rb") as raw:
        for expected_first, expected_b in batches(n):
            header = raw.read(TILE.size)
            require(len(header) == TILE.size, "Truncated tile header")
            require(TILE.unpack(header) == (MAGIC, expected_first, expected_b, 2 * ROWS),
                    "Wrong tile identity, position, batch, or gate/up extent")
            payload = raw.read(expected_b * ROW_BYTES)
            require(len(payload) == expected_b * ROW_BYTES, "Truncated packed activations")
            packed.update(payload)
            encoded = [unpack(payload[i:i + ROW_BYTES]) for i in range(0, len(payload), ROW_BYTES)]
            actual = raw.read(expected_b * 2 * ROWS * signed_q40.size)
            require(len(actual) == expected_b * 2 * ROWS * signed_q40.size, "Truncated hardware output")
            output.update(actual)
            # Hardware PIO order is [row, token]. Keep host model translation
            # position-oriented, so a row/result permutation cannot mask itself.
            for t, blocks in enumerate(encoded):
                for row, expected in enumerate(scores(blocks, weights)):
                    got, = signed_q40.unpack_from(actual, (row * expected_b + t) * signed_q40.size)
                    if got != expected:
                        role = "gate" if row < ROWS else "up"
                        raise ValueError(f"Q40 mismatch at {role}[{row % ROWS}], position {expected_first+t}: "
                                         f"got {got}, expected {expected}")
                    result_count += 1
        require(not raw.read(1), "Trailing tile data")
    return {"positions": n, "tile_batches": [b for _, b in batches(n)], "checked_results": result_count,
            "activation_q8_sha256": packed.hexdigest(), "row_major_tile_outputs_sha256": output.hexdigest(),
            "archive_sha256": sha_file(path)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model", type=Path)
    parser.add_argument("trace", type=Path)
    parser.add_argument("positions", type=int)
    parser.add_argument("--expected-activation-sha",
                        help="Optional independently pinned packed input digest for the same prompt/build")
    args = parser.parse_args()
    require(1 < args.positions <= 128, "Wrong frozen prefill scope")
    require(sha_file(args.model) == MODEL_SHA, "Wrong pinned model")
    weights = []
    with args.model.open("rb") as gguf:
        for role in ("gate", "up"):
            gguf.seek(WEIGHT_OFFSETS[role])
            for _ in range(ROWS):
                weights.append(unpack(gguf.read(ROW_BYTES)))
    result = audit(args.trace, weights, args.positions)
    if args.expected_activation_sha:
        require(result["activation_q8_sha256"] == args.expected_activation_sha,
                "Live packed activations differ from independently pinned expected inputs")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
