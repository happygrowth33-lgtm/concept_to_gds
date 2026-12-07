"""Adapt the two immutable fused FFN cases to the PFL DMA replay."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def untile(path, record_bytes):
    records = [bytes.fromhex(line)[::-1] for line in path.read_text().splitlines()]
    if any(len(row) != record_bytes for row in records):
        raise ValueError(f"malformed {path.name}")
    return records


def dump(path, data, width):
    path.write_text("".join(data[i:i + width][::-1].hex() + "\n" for i in range(0, len(data), width)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fused_vectors", type=Path)
    parser.add_argument("control_vectors", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    act = untile(args.fused_vectors / "act.hex", 34)
    weights = b"".join(untile(args.fused_vectors / "weights.hex", 34))
    q40 = untile(args.fused_vectors / "down.hex", 8)
    if len(act) != 40 or len(weights) != 4177920 or len(q40) != 1280:
        raise ValueError("expected two captured positions and a complete Gemma FFN tensor set")
    args.output.mkdir()
    jobs = [" ".join((args.control_vectors / "jobs.txt").read_text().splitlines()[0].split()[:4]) + " 0"]
    for name in ("0.input.hex", "0.q40.hex"):
        shutil.copyfile(args.control_vectors / name, args.output / name)

    cases = []
    for i, weight_base in enumerate((0x2000_0000, 0)):
        payload = b"".join(act[20*i:20*(i+1)]) + b"\xce"*8 + weights
        expected = b"".join(q40[640*i:640*(i+1)])
        dump(args.output / f"{i+1}.input.hex", payload, 16)
        dump(args.output / f"{i+1}.q40.hex", expected, 8)
        jobs.append(f"20 640 1 {weight_base:08x} 1")
        cases.append({"case": i+1, "input_bytes": len(payload), "result_bytes": len(expected),
                      "input_sha256": hashlib.sha256(payload).hexdigest(),
                      "result_sha256": hashlib.sha256(expected).hexdigest()})
    # Repeat the projection control after the two fused commands without reset.
    for suffix in ("input.hex", "q40.hex"):
        shutil.copyfile(args.output / f"0.{suffix}", args.output / f"3.{suffix}")
    jobs.append(jobs[0])
    (args.output / "jobs.txt").write_text("\n".join(jobs) + "\n")
    (args.output / "fused.json").write_text(json.dumps(cases, indent=2) + "\n")


if __name__ == "__main__":
    main()
