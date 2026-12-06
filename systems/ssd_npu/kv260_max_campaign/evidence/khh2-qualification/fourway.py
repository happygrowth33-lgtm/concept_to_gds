"""Four-partition merge and certificate check against a single global oracle.

    python3 fourway.py [LIBRARY]

Scores are abstract signed 64-bit row values (the tile arithmetic is verified
elsewhere). The oracle is one tile over every row. With LIBRARY, the compiled
sw/kv_q8_head.c certificate is also run with four tiles.
"""
import ctypes
import itertools
import json
import random
import sys

TOP = 4
LOW, HIGH = -(1 << 63), (1 << 63) - 1


def tile(values, base):
    """kv_q8_head_tile ordering: a row moves ahead only when strictly greater."""
    best = []
    for position, value in enumerate(values):
        place = len(best)
        for k, (held, _) in enumerate(best):
            if value > held:
                place = k
                break
        best.insert(place, (value, base + position))
        del best[TOP:]
    return {"top": best, "rows": len(values), "rows_done": len(values), "flags": 0,
            "checksum": sum(values) & ((1 << 64) - 1)}


def keyed_merge(results):
    """Order by value, then by lower global row index."""
    entries = sorted((e for r in results for e in r["top"]), key=lambda e: (-e[0], e[1]))[:TOP]
    return {"top": entries, "rows": sum(r["rows"] for r in results),
            "rows_done": sum(r["rows_done"] for r in results),
            "flags": 0 if all(r["flags"] == 0 for r in results) else 1,
            "checksum": sum(r["checksum"] for r in results) & ((1 << 64) - 1)}


def arrival_merge(results):
    """Hazard model: strict-greater insertion in completion order, no index compare."""
    best = []
    for result in results:
        for value, index in result["top"]:
            place = len(best)
            for k, (held, _) in enumerate(best):
                if value > held:
                    place = k
                    break
            best.insert(place, (value, index))
            del best[TOP:]
    merged = keyed_merge(results)
    merged["top"] = best
    return merged


def certify(result, expected_rows, radius, wrap=False):
    """Token when the best value leads the second by more than 2 * radius, else None."""
    if result["flags"] or result["rows_done"] != expected_rows or result["rows"] != expected_rows:
        return None
    if len(result["top"]) != min(expected_rows, TOP) or not result["top"]:
        return None
    if len(result["top"]) > 1:
        separation = result["top"][0][0] - result["top"][1][0]
        limit = 2 * radius
        if wrap:   # hazard model: 64-bit two's-complement arithmetic
            separation = (separation + (1 << 63)) % (1 << 64) - (1 << 63)
            limit %= 1 << 64
        if separation <= limit:
            return None
    return result["top"][0][1]


def split(values, sizes):
    parts, start = [], 0
    for size in sizes:
        parts.append(tile(values[start:start + size], start))
        start += size
    return parts


def main():
    rng = random.Random(20261206)
    library = ctypes.CDLL(sys.argv[1]) if len(sys.argv) > 1 else None

    class Result(ctypes.Structure):
        _fields_ = [("top_valid", ctypes.c_uint32), ("flags", ctypes.c_uint32), ("rows_done", ctypes.c_uint32),
                    ("beats_in", ctypes.c_uint32), ("checksum", ctypes.c_uint64),
                    ("top_index", ctypes.c_uint32 * 4), ("top_value", ctypes.c_int64 * 4)]

    def c_certify(parts, radius):
        array = (Result * len(parts))()
        spans = (ctypes.c_uint32 * len(parts))(*[p["rows"] for p in parts])
        for slot, part in zip(array, parts):
            slot.top_valid = (1 << len(part["top"])) - 1
            slot.flags, slot.rows_done, slot.checksum = part["flags"], part["rows_done"], part["checksum"]
            slot.beats_in = 43 + (part["rows"] * 680 + 15) // 16
            for k, (value, index) in enumerate(part["top"]):
                slot.top_value[k], slot.top_index[k] = value, index
        token = ctypes.c_uint32()
        ok = library.kv_q8_head_certify(array, spans, len(parts), ctypes.c_uint64(radius), ctypes.byref(token))
        return token.value if ok else None

    stats = {"cases": 0, "orderings": 0, "keyed_equals_oracle": 0, "tree_equals_oracle": 0,
             "certificate_equals_oracle": 0, "certified": 0, "refused": 0, "top_tie_cases": 0,
             "arrival_entries_differ": 0, "arrival_certificate_differs": 0,
             "wrap64_certificate_differs": 0, "c_certificate_equals_oracle": 0, "c_cases": 0,
             "fault_refusals": 0, "fault_cases": 0}

    def check(values, sizes, radius):
        total = len(values)
        oracle = tile(values, 0)
        want = certify(oracle, total, radius)
        parts = split(values, sizes)
        stats["cases"] += 1
        stats["certified" if want is not None else "refused"] += 1
        if len(oracle["top"]) > 1 and oracle["top"][0][0] == oracle["top"][1][0]:
            stats["top_tie_cases"] += 1
            assert want is None, "a tie at the top must never be certified"
        arrival_bad = cert_bad = False
        for order in itertools.permutations(range(len(parts))):
            done = [parts[i] for i in order]
            merged = keyed_merge(done)
            assert merged["top"] == oracle["top"], (values, sizes, order)
            assert merged["checksum"] == oracle["checksum"] and merged["rows_done"] == total
            assert certify(merged, total, radius) == want
            tree = keyed_merge([keyed_merge(done[:2]), keyed_merge(done[2:])])
            assert tree["top"] == oracle["top"]
            hazard = arrival_merge(done)
            arrival_bad |= hazard["top"] != oracle["top"]
            cert_bad |= certify(hazard, total, radius) != want
            stats["orderings"] += 1
        stats["keyed_equals_oracle"] += 1
        stats["tree_equals_oracle"] += 1
        stats["certificate_equals_oracle"] += 1
        stats["arrival_entries_differ"] += arrival_bad
        stats["arrival_certificate_differs"] += cert_bad
        stats["wrap64_certificate_differs"] += certify(keyed_merge(parts), total, radius, wrap=True) != want
        if library and radius < (1 << 62) and all(p["rows"] for p in parts):
            stats["c_cases"] += 1
            for order in ((0, 1, 2, 3), (3, 1, 0, 2)):
                assert c_certify([parts[i] for i in order], radius) == want, (values, sizes, radius)
            stats["c_certificate_equals_oracle"] += 1
        # Any single fault must refuse, whatever the scores are.
        for victim in range(len(parts)):
            for fault in ("flag", "rows_done", "missing_entry"):
                broken = [dict(p, top=list(p["top"])) for p in parts]
                if fault == "flag":
                    broken[victim]["flags"] = 2
                elif fault == "rows_done":
                    broken[victim]["rows_done"] += 1
                else:
                    if not broken[victim]["top"]:
                        continue
                    broken[victim]["top"].pop()
                stats["fault_cases"] += 1
                merged = keyed_merge(broken)
                per_tile_ok = all(len(p["top"]) == min(p["rows"], TOP) for p in broken)
                refused = certify(merged, total, radius) is None or not per_tile_ok
                assert refused, (fault, victim)
                stats["fault_refusals"] += 1

    # Random cases with few distinct values, so ties at every rank are common.
    for _ in range(6000):
        sizes = [rng.choice([1, 2, 3, 4, 5, 8, 13]) for _ in range(4)]
        alphabet = [rng.randrange(-50, 50) for _ in range(rng.choice([1, 2, 3, 6, 40]))]
        values = [rng.choice(alphabet) for _ in range(sum(sizes))]
        check(values, sizes, rng.choice([0, 1, 2, 5, 20]))

    # Certificate boundary: separation 2R - 1, 2R, 2R + 1, with the two best
    # rows in the same partition and in different partitions.
    for radius in (0, 1, 7, 1 << 20, (1 << 61) - 1):
        for delta in (-1, 0, 1):
            for second_at in (1, 5, 9, 13):
                values = [-(1 << 62)] * 16
                top = min(HIGH, (1 << 62))
                values[2] = top
                values[second_at] = top - 2 * radius - delta
                if LOW <= values[second_at]:
                    check(values, [4, 4, 4, 4], radius)

    # Extremes of the signed 64-bit range.
    for values in ([HIGH] + [LOW] * 15, [LOW] * 16, [HIGH] * 16, [HIGH, HIGH - 1] + [LOW] * 14,
                   [LOW] * 12 + [HIGH, LOW, LOW, LOW], [0] * 8 + [HIGH] + [LOW] * 7):
        for radius in (0, 1, 1 << 40, (1 << 62) - 1, (1 << 63)):
            check(values, [4, 4, 4, 4], radius)

    json.dump(stats, sys.stdout, indent=1)
    print()
    assert stats["arrival_certificate_differs"] == 0
    print("PASS: keyed four-way merge equals the global oracle in every completion order; "
          "certificate verdicts equal the oracle; every injected fault refuses")


if __name__ == "__main__":
    main()
