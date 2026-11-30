"""Generate transactions and golden rows from the matrix-level contract."""
import argparse
from random import Random


def pack(values, bits):
    mask = (1 << bits) - 1
    return sum((value & mask) << (bits * lane) for lane, value in enumerate(values))


def random_matrix(rows, columns, rng):
    return [[rng.randint(-128, 127) for _ in range(columns)] for _ in range(rows)]


def emit(code, payload=0, last=0, gap=0):
    print(f"{code} {payload:032x} {last} {gap}")


def send(a, b, delay):
    for k, b_row in enumerate(b):
        payload = pack([row[k] for row in a], 8) | (pack(b_row, 8) << 32)
        emit(1, payload, int(k == len(b) - 1), delay())


def transaction(a, b, delay):
    send(a, b, delay)
    for i, a_row in enumerate(a):
        row = [sum(x * y for x, y in zip(a_row, column)) for column in zip(*b)]
        emit(2, pack(row, 32), int(i == 3), delay())


def main(benchmark_only):
    rng = Random(42)

    def no_delay():
        return 0

    def stalls():
        return rng.randrange(4)

    emit(0)
    for k in (1, 4, 16, 64):
        emit(3, k + 4)
        transaction(random_matrix(4, k, rng), random_matrix(k, 4, rng), no_delay)
        emit(4)
    if benchmark_only:
        return
    transaction([[-128], [127], [0], [-1]], [[-128, -1, 0, 127]], stalls)

    # Abandon a partial input, then abandon an unconsumed output.
    emit(1, 0x01020304FFFEFDFC)
    emit(0)
    send([[-128], [127], [0], [-1]], [[-128, -1, 0, 127]], no_delay)
    emit(0)

    # 131073 * 16384 crosses the signed INT32 boundary by one product.
    k = 131073
    transaction([[-128] * k for _ in range(4)], [[-128] * 4] * k, no_delay)
    for _ in range(48):
        k = rng.randrange(1, 65)
        transaction(random_matrix(4, k, rng), random_matrix(k, 4, rng), stalls)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-only", action="store_true")
    main(parser.parse_args().benchmark_only)
