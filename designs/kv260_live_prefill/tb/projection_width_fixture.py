"""Freeze mixed-width RTL jobs from the native graph capture and direct GGUF bytes."""

import argparse
from contextlib import ExitStack
from fractions import Fraction
import hashlib
import json
import math
import mmap
from pathlib import Path
import struct


MODEL_SHA256 = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
BLOCK = struct.Struct("<e32b")
Q40 = 1 << 40
UNIT_ROUNDOFF = 2 ** -24
PACKED_WEIGHTS_BASE = 0x1000_0000


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dot_q40(activation, weight):
    terms = []
    for offset in range(0, len(weight), BLOCK.size):
        a, *x = BLOCK.unpack_from(activation, offset)
        w, *y = BLOCK.unpack_from(weight, offset)
        dot = sum(xv * yv for xv, yv in zip(x, y))
        terms.append(Fraction(a) * Fraction(w) * dot)
    exact = sum(math.floor(value * Q40) for value in terms)
    if not -(1 << 63) <= exact < (1 << 63):
        raise ValueError("Q40 result overflows")
    # Conservative FP32 operation count across block products and additions.
    u = (4 * len(terms) + 8) * UNIT_ROUNDOFF
    bound = u / (1 - u) * math.fsum(abs(value) for value in terms) + len(terms) / Q40
    return exact, bound


def hex_lines(data, word_size):
    return "".join(
        data[offset:offset + word_size][::-1].hex() + "\n"
        for offset in range(0, len(data), word_size)
    )


def add_case(out, cases, job, activations, weights, natives, blocks, row_start,
             weight_address, packed_padding):
    result = []
    equal_f32 = 0
    max_error = 0.0
    max_ratio = 0.0
    for row, weight in enumerate(weights):
        for token, activation in enumerate(activations):
            value, native_bound = dot_q40(activation, weight)
            result.append(value)
            if natives is not None:
                native = natives[token][row]
                converted = value / Q40
                error = abs(converted - native)
                if not math.isfinite(error) or error > native_bound:
                    raise ValueError(f"{job['tensor']} {row_start+row=} {token=} {error=} {native_bound=}")
                equal_f32 += struct.pack("<f", converted) == struct.pack("<f", native)
                max_error = max(max_error, error)
                max_ratio = max(max_ratio, error / native_bound)
    # Nonzero padding distinguishes a width/stride bug from zero-valued data.
    payload = b"".join(row + b"\xce" * (-len(row) % 16) for row in activations)
    payload += b"".join(weights)
    if packed_padding is None:
        payload += b"\xa5" * (-len(payload) % 16)
    else:
        payload += packed_padding
    expected = struct.pack(f"<{len(result)}q", *result)
    case_id = len(cases)
    (out / f"{case_id}.input.hex").write_text(hex_lines(payload, 16))
    (out / f"{case_id}.q40.hex").write_text(hex_lines(expected, 8))
    cases.append({
        "case": case_id, "tensor": job["tensor"], "phase": job["phase"],
        "graph": job["graph"], "graph_step": job["step"], "blocks": blocks,
        "row_start": row_start, "rows": len(weights), "batch": len(activations),
        "input_bytes": len(payload), "weight_address": weight_address,
        "result_words": len(result), "input_sha256": sha(payload),
        "result_sha256": sha(expected), "native_compared": len(result) if natives is not None else 0,
        "native_float32_bit_equal": equal_f32, "native_max_abs_error": max_error,
        "native_max_bound_ratio": max_ratio,
    })


def case_from_capture(out, cases, gguf, capture, job, tensor, sampled_rows, full,
                      synthetic_width=None, packed=None, batch_limit=None):
    k, total_rows, batch = job["K"], job["rows"], job["batch"]
    if tensor["shape"] != [k, total_rows] or tensor["type"] != "Q8_0" or k % 32:
        raise ValueError(f"Unexpected GGUF tensor: {tensor['name']}")
    width = k // 32 * BLOCK.size
    selected_rows = total_rows if full else min(sampled_rows, total_rows)
    row_start = total_rows - selected_rows
    if packed is not None and row_start * width % 16:
        row_start -= 1
    row_end = row_start + selected_rows
    input_offset = job["input_offset"]
    source = tensor["source_offset"]
    if tensor["length"] != width * total_rows or job["input_bytes"] != batch * width:
        raise ValueError("Invalid tensor or activation extent")
    act = capture[input_offset:input_offset + batch * width]
    native_start = job["native_f32_offset"]
    native = capture[native_start:native_start + job["native_f32_bytes"]]
    if sha(act) != job["input_sha256"] or sha(native) != job["native_f32_sha256"] or len(native) != batch * total_rows * 4:
        raise ValueError(f"Invalid capture record: {job['tensor']}")

    blocks = synthetic_width if synthetic_width is not None else k // 32
    active_width = blocks * BLOCK.size
    activations = [act[t * width:t * width + active_width] for t in range(batch)]
    weights = [
        gguf[source + r * width:source + r * width + active_width]
        for r in range(row_start, row_end)
    ]
    native_rows = None
    if synthetic_width is None:
        native_rows = [
            struct.unpack_from(f"<{selected_rows}f", native, (t * total_rows + row_start) * 4)
            for t in range(batch)
        ]
    else:
        # Exercise odd widths and an odd batch with truncated actual native rows.
        activations = activations[:3]
        job = {**job, "phase": "directed_truncated"}
    if batch_limit is not None:
        activations = activations[:batch_limit]
        native_rows = native_rows[:batch_limit]
    weight_address = 0
    padding = None
    if packed is not None:
        start = tensor["offset"] + row_start * width
        raw_length = selected_rows * width
        end = start + raw_length
        pad_end = (end + 15) & ~15
        if start % 16 or pad_end > len(packed):
            raise ValueError("unaligned or out-of-range direct model weight span")
        if packed[start:end] != b"".join(weights):
            raise ValueError("packed weight bytes differ from the independent GGUF source")
        weight_address = PACKED_WEIGHTS_BASE + start
        padding = packed[end:pad_end]
        weights = [packed[i:i + width] for i in range(start, end, width)]
    add_case(out, cases, job, activations, weights, native_rows, blocks, row_start, weight_address, padding)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gguf", type=Path)
    parser.add_argument("tensors", type=Path, help="SHA-bound GGUF tensor manifest")
    parser.add_argument("capture_index", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--full-example", action="store_true", help="Check all rows in one prefill command per width")
    parser.add_argument("--packed-weights", type=Path, help="verified read-only projection segment")
    parser.add_argument("--rows", type=int, default=3, help="Retain this many contiguous tail rows per job")
    args = parser.parse_args()
    if not 2 <= args.rows <= 8:
        parser.error("sample rows must be in 2..8")

    tensors = json.loads(args.tensors.read_text())
    index = json.loads(args.capture_index.read_text())
    capture_file = args.capture_index.with_name(index["binary_name"])
    entries = {item["id"]: item for item in tensors["tensors"]}
    cases = []
    with args.gguf.open("rb") as model_fd, capture_file.open("rb") as capture_fd:
        actual_sha = hashlib.file_digest(model_fd, "sha256").hexdigest()
        if actual_sha != MODEL_SHA256 or actual_sha != tensors["model_sha256"] or actual_sha != index["model_sha256"]:
            raise ValueError("wrong frozen GGUF or capture lineage")

        args.output.mkdir(parents=True)
        full_widths = set()
        directed = None
        with ExitStack() as stack:
            gguf = stack.enter_context(mmap.mmap(model_fd.fileno(), 0, access=mmap.ACCESS_READ))
            capture = stack.enter_context(mmap.mmap(capture_fd.fileno(), 0, access=mmap.ACCESS_READ))
            packed = None
            if args.packed_weights is not None:
                segment = next(item for item in tensors["segments"] if item["name"] == "projections")
                packed_fd = stack.enter_context(args.packed_weights.open("rb"))
                packed = stack.enter_context(mmap.mmap(packed_fd.fileno(), 0, access=mmap.ACCESS_READ))
                if len(packed) != segment["length"] or sha(packed) != segment["sha256"]:
                    raise ValueError("packed body image hash mismatch")
            for job in index["jobs"]:
                tensor = entries[job["tensor_id"]]
                if tensor["segment"] != "projections":
                    continue
                if tensor["name"] != job["tensor"]:
                    raise ValueError("capture tensor ID/name mismatch")
                k = job["K"]
                prefill = job["phase"] == "prefill"
                full = args.full_example and prefill and k not in full_widths
                if full:
                    full_widths.add(k)
                case_from_capture(args.output, cases, gguf, capture, job, tensor, args.rows, full, packed=packed)
                if prefill and k == 2048 and directed is None:
                    directed = job, tensor
            if not directed:
                raise ValueError("missing native FFN down capture")
            if packed is not None:
                for batch in (3, 5):
                    case_from_capture(args.output, cases, gguf, capture, *directed, args.rows, False,
                                      packed=packed, batch_limit=batch)
            for blocks in (1, 63, 31, 33):
                case_from_capture(
                    args.output, cases, gguf, capture, *directed, args.rows, False, synthetic_width=blocks
                )

    (args.output / "jobs.txt").write_text(
        "".join(f"{case['blocks']} {case['rows']} {case['batch']} {case['weight_address']:08x} 0\n" for case in cases)
    )
    manifest = {
        "model_sha256": MODEL_SHA256,
        "capture_index_sha256": sha(args.capture_index.read_bytes()),
        "tensor_manifest_sha256": sha(args.tensors.read_bytes()),
        "jobs": cases,
    }
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Frozen {len(cases)} jobs and {sum(item['result_words'] for item in cases)} exact Q40 values")


if __name__ == "__main__":
    main()
