"""Generate DMA descriptors and expected outputs from the integer attention contract."""
import argparse
import json
from pathlib import Path
from random import Random
import runpy


kernel = runpy.run_path(str(Path(__file__).resolve().parents[1] / "kv_attention/model.py"))
pack = kernel["pack"]
reference = kernel["reference"]


def emit(mode, base, tag, epoch, query, pages, *, count=None, fault=0, stall=0):
    expected = reference(query, pages) if mode == 0 else (0, 0)
    if count is None:
        count = len(pages)
    header = (mode, base, count, pack(query, 4), tag, epoch, fault, stall, *expected)
    print(*(f"{field:x}" for field in header))
    for page in pages:
        print(f"{sum(int(visible) << i for i, (visible, _, _) in enumerate(page)):x}")
        keys = [lane for _, key, _ in page for lane in key]
        for start in (0, 8):
            print(f"{pack(keys[start:start + 8], 4):x}")
        for _, _, value in page:
            print(f"{pack(value, 8):x}")


def synthetic(seed):
    rng = Random(seed)

    def random_pages(count):
        return [[(bool(rng.getrandbits(1)), [rng.randrange(-8, 8) for _ in range(4)],
                  [rng.randrange(-128, 128) for _ in range(4)]) for _ in range(4)]
                for _ in range(count)]

    query = [-8, -4, 3, 7]
    pages = random_pages(4)
    emit(0, 0x1000, 1, 1, query, pages)
    for base, count in ((0x2000, 0), (0x2000, 5), (0x2002, 1), (0xfffffffc, 1)):
        emit(1, base, 2, count, query, [], count=count, stall=2)
    emit(0, 0xffffffe4, 3, 1, query, pages[:1], stall=3)
    emit(2, 0x3000, 4, 1, query, pages, fault=5)
    emit(0, 0x3100, 4, 2, query, pages[:2])
    emit(3, 0x4000, 5, 1, query, pages)
    emit(0, 0x4100, 5, 2, query, pages[:3])
    for i in range(12):
        emit(0, 0x5000 + 128 * i, 32 + i, i % 16, [rng.randrange(-8, 8) for _ in range(4)],
             random_pages(1 + i % 4), stall=i % 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-only", action="store_true",
                        help="the mapped netlist runs the full synthetic suite")
    parser.add_argument("--seed", type=int, default=598)
    parser.add_argument("--gemma-trace", type=Path)
    args = parser.parse_args()
    if args.gemma_trace:
        trace = json.loads(args.gemma_trace.read_text())
        for i, case in enumerate(trace["cases"]):
            emit(0, 0x10000 + 128 * i, i + 1, 1, case["query"], case["pages"])
    else:
        synthetic(args.seed)


if __name__ == "__main__":
    main()
