#!/usr/bin/env python3
"""Generate deterministic GPIO transactions using an independent int8 dot oracle."""

import random


def read(address, value=0, error=False):
    print(f"2 {address:02x} {value & 0xffffffff:08x} {int(error)} 0")


def write(address, value=0, error=False):
    print(f"1 {address:02x} {value & 0xffffffff:08x} {int(error)} 0")


def pack(values):
    return int.from_bytes(bytes(v & 0xff for v in values), "little")


def run_block(x, y, completed):
    write(0x24)
    for i in range(0, 32, 4):
        write(0x28, pack(x[i:i + 4]))
        write(0x2C, pack(y[i:i + 4]))
    for lane in range(4):
        expected = sum(a * b for i, (a, b) in enumerate(zip(x, y)) if (i % 8) // 2 == lane)
        read(0x30 + lane * 4, expected)
    read(0x44, completed)


def main():
    print("4 q8-protocol 0")
    print("0")
    read(0x24, 0x51384431)
    read(0x44, 0)
    for address in (0x28, 0x2c):
        write(address, error=True)
        read(address, error=True)
    for address in (0x30, 0x34, 0x38, 0x3c):
        write(address, error=True)
        read(address, error=True)
    write(0x44, error=True)
    write(0x24, 7, error=True)
    write(0x24)
    write(0x2c, error=True)
    write(0x28, 0x80808080)
    write(0x28, 0x7f7f7f7f, error=True)
    write(0x24, 7, error=True)
    write(0x2c, 0x80808080)
    for _ in range(7):
        write(0x28)
        write(0x2c)
    read(0x30, 32768)
    read(0x34, 32768)
    read(0x38)
    read(0x3c)
    read(0x44, 1)
    write(0x24)
    write(0x28)
    print("0")
    write(0x2c, error=True)
    read(0x44, 0)
    read(0x30, error=True)
    vectors = [([-128] * 32, [-128] * 32), ([-128] * 32, [127] * 32)]
    for index in range(32):
        x = [0] * 32
        x[index] = -1
        vectors.append((x, list(range(32, 64))))
    rng = random.Random(0xA53)
    for _ in range(64):
        vectors.append(tuple([rng.randrange(-128, 128) for _ in range(32)] for _ in range(2)))
    for index, (x, y) in enumerate(vectors, 1):
        print(f"4 q8-block-{index} 0")
        run_block(x, y, index)


if __name__ == "__main__":
    main()
