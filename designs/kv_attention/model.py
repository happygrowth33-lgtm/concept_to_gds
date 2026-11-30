"""Generate protocol stimulus and golden integer attention results."""
import argparse
from random import Random


def pack(values, bits):
    return sum((value & ((1 << bits) - 1)) << (bits * i) for i, value in enumerate(values))


def emit(opcode, *fields):
    print(opcode, *(f"{field:x}" for field in fields))


def request(tag, epoch, query, pages):
    emit(1, tag, epoch, len(pages), pack(query, 4))


def send_page(tag, epoch, index, page, final=False):
    mask = sum(int(visible) << i for i, (visible, _, _) in enumerate(page))
    keys = pack([value for _, key, _ in page for value in key], 4)
    values = pack([value for _, _, vector in page for value in vector], 8)
    emit(2, tag, epoch, index, mask, keys, values, int(final))


def reference(query, pages):
    tokens = [(key, value) for page in pages for visible, key, value in page if visible]
    weights = [2 ** (min(7, max(-8, sum(a * b for a, b in zip(query, key)))) + 8)
               for key, _ in tokens]
    sums = [sum(weight * token[1][lane] for weight, token in zip(weights, tokens))
            for lane in range(4)]
    return sum(weights), pack(sums, 28)


def transaction(tag, epoch, query, pages, order, *, faults=False, reset_result=False,
                stall=0, budget=0):
    request(tag, epoch, query, pages)
    if faults:
        send_page(tag, (epoch - 1) & 15, order[0], pages[order[0]])
        send_page(tag ^ 1, epoch, order[0], pages[order[0]])
        if len(pages) < 4:
            send_page(tag, epoch, len(pages), pages[0])
    for step, index in enumerate(order):
        send_page(tag, epoch, index, pages[index], final=step == len(order) - 1)
        if faults and step == 0 and len(order) > 1:
            send_page(tag, epoch, index, [(True, [7] * 4, [127] * 4)] * 4)
    emit(4 if reset_result else 3, tag, epoch, *reference(query, pages), stall, budget)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-only", action="store_true",
                        help="the mapped netlist runs the full public suite")
    parser.add_argument("--seed", default=270, type=int)
    args = parser.parse_args()
    rng = Random(args.seed)

    def lanes(low, high):
        return [rng.randint(low, high) for _ in range(4)]

    def page():
        return [(rng.randrange(4) != 0, lanes(-8, 7), lanes(-128, 127)) for _ in range(4)]

    emit(0)
    high = [(True, [-8] * 4, [-128, 127, -1, 1])] * 4
    low = [(True, [7] * 4, [5, -7, 32, -4])] * 4
    empty = [(False, [7] * 4, [127] * 4)] * 4
    query = [-8] * 4
    transaction(1, 1, query, [high] * 4, [0, 1, 2, 3], budget=128)
    transaction(2, 1, query, [empty], [0], budget=128)
    transaction(3, 1, query, [high, low, empty], [2, 0, 1], faults=True, stall=4)
    transaction(4, 1, query, [high], [0], reset_result=True, stall=3)
    emit(0)
    transaction(4, 2, query, [low], [0], faults=True)

    request(5, 1, query, [high, low])
    send_page(5, 1, 0, high)
    emit(0)
    transaction(5, 2, query, [low, high], [1, 0], faults=True, stall=2)

    for i in range(64):
        pages = [page() for _ in range(rng.randint(1, 4))]
        order = list(range(len(pages)))
        rng.shuffle(order)
        transaction(16 + i, i % 16, lanes(-8, 7), pages, order,
                    faults=i % 3 == 0, stall=rng.randrange(4))


if __name__ == "__main__":
    main()
