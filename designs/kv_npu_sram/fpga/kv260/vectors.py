"""Emit a deterministic sequence of KV260 bridge operations and golden values."""
import argparse
import json
from pathlib import Path
from random import Random
import runpy


model = runpy.run_path(str(Path(__file__).resolve().parents[2] / "model.py"))
write, read, configure, load, result = (
    model[name] for name in ("write", "read", "configure", "load", "result")
)


def query_case(name, query, pages, tag, epoch):
    print("4", name, len(pages))
    configure(query, len(pages), tag, epoch)
    load(pages, readback=True)
    write(0, 1)
    print("3")
    result(query, pages, tag, epoch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gemma_trace", type=Path)
    args = parser.parse_args()
    trace = json.loads(args.gemma_trace.read_text())
    if not trace["cases"]:
        raise ValueError("Gemma capture is empty")

    print("0")
    read(0, 0)
    read(0x80, 0, error=1)
    read(0x40, 0, error=1)
    write(0x83, 0xA5A5A5A5, error=1)
    write(0, 1, error=1)
    configure([-8] * 4, 1, 1, 1)
    write(0x80, 15)
    write(0, 1, error=1)
    high = [(True, [-8] * 4, [-128, 127, -1, 1])] * 4
    empty = [(False, [7] * 4, [127] * 4)] * 4
    query_case("signed_extremes", [-8] * 4, [high] * 4, 1, 1)
    query_case("all_masked", [-8] * 4, [empty], 2, 1)

    print("0")
    read(0, 0)
    read(0x80, 0, error=1)
    read(0x0C, 0, error=1)
    rng = Random(598)
    for i in range(12):
        pages = [
            [(bool(rng.getrandbits(1)), [rng.randrange(-8, 8) for _ in range(4)],
              [rng.randrange(-128, 128) for _ in range(4)]) for _ in range(4)]
            for _ in range(1 + i % 4)
        ]
        query = [rng.randrange(-8, 8) for _ in range(4)]
        query_case(f"seed598_{i:02d}", query, pages, 3 + i, i % 16)

    for i, case in enumerate(trace["cases"]):
        name = f"gemma_p{case['prompt_index']}_step{case['decode_step']}_l{case['layer']}"
        query_case(name, case["query"], case["pages"], 32 + i, 2)


if __name__ == "__main__":
    main()
