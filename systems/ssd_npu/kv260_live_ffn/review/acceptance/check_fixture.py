#!/usr/bin/env python3
"""Recompute the ordered positive PFL1 DMA fixtures and, when supplied, raw readback."""

import argparse
import json
from pathlib import Path
import struct

from check_run import json_lines, require
from numeric import scores, sha_file, unpack


CASES = (
    ("signed_b1", 5, 1, 0, 0, 5, 0, 1),
    ("signed_b3", 4, 3, 0, 0, 4, 0, 3),
    ("signed_b3", 4, 3, 16, 2, 2, 1, 2),
    ("storage_layer0_b8", 5, 8, 0, 0, 5, 0, 8),
)
NEGATIVE = ("misaligned_offset", "zero_rows", "oversize_batch", "row_window", "short_output")


def check_case(root, case):
    name, rows, b, offset, row_first, row_count, token_first, token_count = case
    nbytes = 688*b + (((680*rows + 15) // 16) * 16)
    payload = (root / (name + ".input")).read_bytes()
    require(len(payload) == nbytes, f"Wrong DMA image length in {name}")
    act = [unpack(payload[t*688:t*688+680]) for t in range(b)]
    at = b*688
    wgt = [unpack(payload[at+i*680:at+(i+1)*680]) for i in range(rows)]
    require(not any(payload[at+rows*680:]) and not any(any(payload[t*688+680:(t+1)*688])
                                                        for t in range(b)), f"Unexpected input padding in {name}")
    computed = [list(scores(inp, wgt)) for inp in act]
    gold = [v for (v,) in struct.iter_unpack("<q", (root / (name + ".i64le")).read_bytes())]
    all_rows = [computed[t][r] for r in range(rows) for t in range(b)]
    require(gold == all_rows, f"Stored fixture expected differs from integer oracle: {name}")
    values = [all_rows[r*b+t] for r in range(row_first, row_first+row_count)
              for t in range(token_first, token_first+token_count)]
    return {"case": name, "offset": offset, "rows": rows, "batch": b, "row_first": row_first,
            "row_count": row_count, "token_first": token_first, "token_count": token_count, "status": 2,
            "bytes": nbytes, "rows_done": rows, "emitted": rows*b, "flags": 0, "act_beats": 43*b,
            "weight_beats": (rows*680+15)//16, "result_bytes": len(values)*8, "result_words": len(values)*2,
            "pass": True, "observed_q40": values}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vectors", type=Path)
    parser.add_argument("--raw", type=Path)
    parser.add_argument("--offline-double", action="store_true",
                        help="Explicitly exercise a userspace simulator, never count it as device readback")
    args = parser.parse_args()
    for line in (args.vectors / "SHA256SUMS").read_text().splitlines():
        expected, local = line.split()
        require(Path(local).name == local, "Fixture must use local defined filenames")
        require(sha_file(args.vectors / local) == expected, f"Fixture digest mismatch: {local}")
    expected = [check_case(args.vectors, c) for c in CASES]
    scope = "oracle only"
    if args.raw:
        rows = json_lines(args.raw)
        scope = "offline_double" if args.offline_double else "device_ioctl"
        require(rows[0] == {"execution": scope}, "Wrong driver fixture execution source")
        positives, negatives = ([v for v in rows[1:] if key in v] for key in ("case", "rejected_descriptor"))
        require(len(positives) + len(negatives) == len(rows)-1, "Unknown result records")
        require([r["rejected_descriptor"] for r in negatives] == list(NEGATIVE) and
                all((x["errno"], x["pending"], x["pass"]) == (22, 0, True) for x in negatives),
                "Descriptor guard results are incomplete")
        for gold, run in zip(expected, positives, strict=True):
            require(all(run[key] == v for key, v in gold.items()), f"Raw positive differs: {gold['case']}")
            require(run["cycles"] >= gold["bytes"]//16 and
                    0 < run["command_ns"] and 0 < run["readback_ns"] and
                    run["command_ns"] + run["readback_ns"] <= run["kernel_ns"] <= run["ioctl_ns"],
                    f"Invalid command timing: {gold['case']}")
    print(json.dumps({"scope": scope, "positive_cases": len(expected),
                      "fixture_return_words_checked": sum(len(x["observed_q40"]) for x in expected),
                      "descriptor_rejections_checked": len(NEGATIVE) if args.raw else 0}, indent=2))


if __name__ == "__main__":
    main()
