"""Compare tiled decode attention with a dense, independent FP64 reference."""
import json
import math
from pathlib import Path
from random import Random


def dense(query, keys, values, position, window):
    valid = [i for i in range(len(keys))
             if i <= position and (window is None or position - i < window)]
    if not valid:
        return [0.0] * len(query)
    logits = [math.fsum(a * b for a, b in zip(query, keys[i])) / math.sqrt(len(query))
              for i in valid]
    peak = max(logits)
    exp = [math.exp(score - peak) for score in logits]
    denom = math.fsum(exp)
    return [math.fsum(weight * values[i][j] for i, weight in zip(valid, exp)) / denom
            for j in range(len(query))]


def tiled(query, keys, values, position, window, page):
    width = len(query)
    scale = 1 / math.sqrt(width)
    start = max(0, position - window + 1) if window is not None else 0
    stop = min(len(keys), position + 1)
    peak, denom, numerator = -math.inf, 0.0, [0.0] * width
    for offset in range(start // page * page, stop, page):
        indices = range(max(start, offset), min(stop, offset + page))
        logits = [sum(a * b for a, b in zip(query, keys[i])) * scale for i in indices]
        if not logits:
            continue
        next_peak = max(peak, *logits)
        correction = math.exp(peak - next_peak)
        denom *= correction
        numerator = [x * correction for x in numerator]
        for score, i in zip(logits, indices):
            weight = math.exp(score - next_peak)
            denom += weight
            for j, value in enumerate(values[i]):
                numerator[j] += weight * value
        peak = next_peak
    return [x / denom for x in numerator] if denom else numerator


def verify(expected, observed, tolerance):
    error = max(abs(x - y) for x, y in zip(expected, observed, strict=True))
    if not all(math.isfinite(value) for value in observed) or error > tolerance:
        raise ValueError(f"attention mismatch: max absolute error {error:g}")
    return error


def main():
    contract = json.loads(Path(__file__).with_name("contract.json").read_text())
    if contract["kv_heads"] != 1:
        raise ValueError("this fixture expects a single shared KV head")
    rng = Random(270)
    width = contract["head_dimension"]

    def vector():
        return [rng.uniform(-1, 1) for _ in range(width)]

    query_heads = [vector() for _ in range(contract["query_heads"])]
    cases = (
        ("short_global", 65, 62, None),
        ("window_boundary", 545, 530, contract["sliding_window"]),
        ("partial_last_page", 129, 128, None),
        ("empty_snapshot", 0, 0, contract["sliding_window"]),
    )
    report = {}
    for name, length, position, window in cases:
        keys, values = [vector() for _ in range(length)], [vector() for _ in range(length)]
        errors = []
        for query in query_heads:
            expected = dense(query, keys, values, position, window)
            for page in contract["page_sizes_tokens"]:
                observed = tiled(query, keys, values, position, window, page)
                errors.append(verify(expected, observed, contract["absolute_tolerance"]))
        report[name] = {"checks": len(errors), "max_absolute_error": max(errors)}
    try:
        verify([0.0], [1.0], contract["absolute_tolerance"])
    except ValueError:
        pass
    else:
        raise RuntimeError("negative control unexpectedly passed")
    print(json.dumps({"status": "passed", "negative_control": "rejected", "cases": report}, indent=2))


if __name__ == "__main__":
    main()
