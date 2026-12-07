"""Independently resolve the frozen program against a guarded test DDR map."""
import argparse
import json
from pathlib import Path


BASES = (
    0x01000000, 0x09000000, 0x10000000, 0x20000000,
    0x30000000, 0x38000000, 0x40000000,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deck", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    deck = json.loads(args.deck.read_text())
    interval = sorted((base, base + size) for base, size in zip(BASES, deck["arena_bytes"]))
    if any(a[1] > b[0] for a, b in zip(interval, interval[1:])):
        raise ValueError("test addresses alias")
    out = []
    for position, select in ((0, [0]), (0, range(1, deck["warmup_last_command"]+1)),
                             (1, range(1, deck["last_command"]+1))):
        for idx in select:
            words = deck["ops"][idx]["words"].copy()
            for i in range(4, 8):
                region, offset = divmod(words[i], 1 << 28)
                if region:
                    if offset >= deck["arena_bytes"][region - 1]:
                        raise ValueError(f"out of arena command {idx}")
                    words[i] = BASES[region - 1] + offset
            global_layer = bool(words[1] >> 16)
            first_key = 0 if global_layer else max(0, position - 511)
            visible_keys = position - first_key + 1
            if words[0] == 8:
                words[5] += (position + (deck["rope_positions"] if global_layer else 0)) * 1024
            elif words[0] == 11:
                words[8] += visible_keys * 1024
            out.append("".join(f"{x:08x}" for x in reversed(
                [*words, idx | (position << 16), first_key | (visible_keys << 16)]
            )) + "\n")
    args.output.write_text("".join(out))
    print(f"Checked address and expected transfer fixture for {len(out)} command retirements")


if __name__ == "__main__":
    main()
