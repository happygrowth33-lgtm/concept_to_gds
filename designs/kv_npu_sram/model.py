"""Generate bus traffic and expected values from the attention reference."""
import argparse
from pathlib import Path
from random import Random
import runpy


kernel = runpy.run_path(str(Path(__file__).resolve().parents[1] / "kv_attention/model.py"))
pack = kernel["pack"]
reference = kernel["reference"]


def write(addr, value, error=0, stall=0):
    print("1", f"{addr:x} {value & 0xffffffff:x} {error:x} {stall:x}")


def read(addr, value, error=0, stall=0):
    print("2", f"{addr:x} {value & 0xffffffff:x} {error:x} {stall:x}")


def configure(query, count, tag, epoch):
    write(4, pack(query, 4))
    write(8, count | tag << 3 | epoch << 11)


def load(pages, readback=False):
    for index, page in enumerate(pages):
        mask = sum(int(visible) << i for i, (visible, _, _) in enumerate(page))
        keys = pack([lane for _, key, _ in page for lane in key], 4)
        values = pack([lane for _, _, value in page for lane in value], 8)
        words = [mask, keys, keys >> 32, *(values >> (32 * i) for i in range(4))]
        for word_index, word in enumerate(words):
            address = 0x80 + 4 * (index * 7 + word_index)
            write(address, word)
            if readback and word_index in (0, 6):
                read(address, word, stall=2)


def result(query, pages, tag, epoch):
    denom, sums = reference(query, pages)
    read(0x0C, denom)
    for i in range(4):
        lane = (sums >> (28 * i)) & ((1 << 28) - 1)
        read(0x10 + 4 * i, lane - (1 << 28) if lane & (1 << 27) else lane)
    read(0x20, tag | epoch << 8)
    write(0, 1, error=1)  # An unread result must not be replaced.
    write(0, 2)
    read(0, 0)
    read(0x0C, 0, error=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-only", action="store_true",
                        help="the mapped netlist replays the complete suite")
    parser.add_argument("--seed", type=int, default=598)
    args = parser.parse_args()
    rng = Random(args.seed)
    query = [-8, -8, -8, -8]
    high = [(True, [-8] * 4, [-128, 127, -1, 1])] * 4
    empty = [(False, [7] * 4, [127] * 4)] * 4

    print("0")
    read(0, 0, stall=3)
    read(0x80, 0, error=1, stall=2)
    read(0x40, 0, error=1)
    write(0x83, 0xA5A5A5A5, error=1)
    configure(query, 0, 1, 1)
    write(0, 1, error=1)
    configure(query, 4, 1, 1)
    write(0x80, 15)
    write(0, 1, error=1)  # Snapshot is only partially loaded.
    load([high] * 4, readback=True)
    write(0, 1)
    print("3 1")  # Measure under continuous status polling.
    result(query, [high] * 4, 1, 1)

    configure(query, 1, 2, 1)
    write(0, 1)
    write(0x80, 0, error=1)
    read(0x80, 0, error=1)
    write(4, 0, error=1)
    read(0x20, 0, error=1)
    print("3 0")
    result(query, [high], 2, 1)

    configure(query, 4, 2, 2)
    write(0, 1)
    print("4 10")  # Let the kernel accept a page before reset.
    print("0")
    print("4 a0")
    read(0, 0)
    read(0x80, 0, error=1)
    configure(query, 1, 2, 3)
    write(0, 1, error=1)
    load([empty])
    write(0, 1)
    print("3 0")
    result(query, [empty], 2, 3)

    for i in range(12):
        pages = [
            [(bool(rng.getrandbits(1)), [rng.randrange(-8, 8) for _ in range(4)],
              [rng.randrange(-128, 128) for _ in range(4)]) for _ in range(4)]
            for _ in range(rng.randrange(1, 5))
        ]
        query = [rng.randrange(-8, 8) for _ in range(4)]
        tag, epoch = 32 + i, i % 16
        configure(query, len(pages), tag, epoch)
        load(pages)
        write(0, 1)
        print("3 0")
        result(query, pages, tag, epoch)


if __name__ == "__main__":
    main()
