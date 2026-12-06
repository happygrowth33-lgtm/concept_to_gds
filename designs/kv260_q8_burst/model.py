"""Eight little-endian beats and a signed dot product per 64-byte block."""
import random


def cases():
    yield [0] * 32, [127] * 32
    yield [-128] * 32, [-128] * 32
    yield [127] * 32, [-128] * 32
    for index in range(32):
        x = [0] * 32
        x[index] = -128
        yield x, list(range(-16, 16))
    rng = random.Random(0x260)
    for _ in range(32):
        yield [rng.randrange(-128, 128) for _ in range(32)], [rng.randrange(-128, 128) for _ in range(32)]


if __name__ == "__main__":
    for x, y in cases():
        payload = bytes(v % 256 for v in x + y)
        beats = [int.from_bytes(payload[i:i+8], "little") for i in range(0, 64, 8)]
        print(sum(a * b for a, b in zip(x, y)), *(f"{v:016x}" for v in beats))
