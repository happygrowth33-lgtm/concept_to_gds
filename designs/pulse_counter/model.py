"""Generate input and expected-output vectors for the pulse counter."""
from random import Random


def render_vectors(stimulus):
    count = None
    for reset, enable in stimulus:
        if reset:
            count = 0
        elif count is not None and enable:
            count = (count + 1) % 256
        if count is not None:
            print(f"{reset} {enable} {count}")


if __name__ == "__main__":
    random = Random(42)
    directed = [(1, 1), (0, 0)] + [(0, 1)] * 257 + [(0, 0), (1, 1)]
    randomized = [(int(random.randrange(32) == 0), random.randrange(2)) for _ in range(512)]
    render_vectors(directed + randomized)
