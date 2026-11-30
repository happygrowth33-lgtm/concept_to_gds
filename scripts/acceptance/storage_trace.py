"""Replay contract data and independently score observed interface events."""
from collections import deque
from dataclasses import dataclass
import json
from pathlib import Path


@dataclass(frozen=True)
class Record:
    offer: int
    query: int
    vector: int
    threshold: int

    def distance(self):
        # Flipping each signed byte's sign bit maps it onto unsigned order.
        return sum(
            abs(((self.query >> bit) & 255 ^ 128) - ((self.vector >> bit) & 255 ^ 128))
            for bit in range(0, 64, 8)
        )


@dataclass(frozen=True)
class Scenario:
    name: str
    cycles: int
    reset: frozenset
    stalled: frozenset
    records: tuple
    limits: dict

    def stimulus(self, path):
        with path.open("w") as stream:
            print(self.cycles, len(self.records), file=stream)
            for cycle in range(1, self.cycles + 1):
                print(int(cycle in self.reset), int(cycle not in self.stalled), file=stream)
            for record in self.records:
                print(record.offer, f"{record.query:016x}", f"{record.vector:016x}",
                      f"{record.threshold:03x}", file=stream)


def integer(value, lower, upper, field):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"{field} must be an integer between {lower} and {upper}")
    return value


def pack(lanes):
    if not isinstance(lanes, list) or len(lanes) != 8:
        raise ValueError("query and vector require eight lanes")
    return sum((integer(value, -128, 127, "signed lane") & 255) << (8 * lane)
               for lane, value in enumerate(lanes))


def load_scenario(case, source: Path):
    raw = json.loads(source.read_text())
    cycles = integer(raw["cycles"], 2, 4096, "cycles")
    reset = frozenset(integer(tick, 1, cycles, "reset tick") for tick in raw["reset_cycles"])
    if 1 not in reset:
        raise ValueError("each replay starts in reset")
    stalled = set()
    for start, stop in raw["sink_stalls"]:
        start = integer(start, 1, cycles, "stall start")
        stop = integer(stop, start, cycles, "stall stop")
        stalled.update(range(start, stop + 1))
    records = tuple(Record(integer(row["offer"], 2, cycles, "offer"),
                           pack(row["query"]), pack(row["vector"]),
                           integer(row["threshold"], 0, 2047, "threshold"))
                    for row in raw["records"])
    if not 1 <= len(records) <= 4096 or any(
        left.offer > right.offer for left, right in zip(records, records[1:])
    ):
        raise ValueError("records must be ordered by offer tick and fit the replay")
    limits = {key: integer(case[key], lower, upper, key) for key, lower, upper in (
        ("completion_cycles_max", 1, cycles), ("p99_cycles_max", 1, cycles),
        ("retired_min", 1, len(records)), ("aborted_min", 0, len(records)),
    )}
    return Scenario(case["name"], cycles, reset, frozenset(stalled), records, limits)


def flag(value):
    if value not in ("0", "1"):
        raise ValueError(f"unknown handshake bit: {value}")
    return value == "1"


def metrics(scenario, accepted, retired, aborted, completion, latencies):
    if accepted != len(scenario.records):
        raise ValueError(f"{accepted}/{len(scenario.records)} input records accepted")
    if not retired:
        raise ValueError("no matching records retired")
    rank = (99 * retired + 99) // 100
    p99 = sorted(latencies)[rank - 1]
    return {"accepted": accepted, "retired": retired, "aborted": aborted,
            "completion_cycles": completion, "p99_cycles": p99}


def score(scenario, log):
    expected = deque()
    latencies = []
    accepted = aborted = completion = observed = 0
    held = None
    for line in log.read_text().splitlines():
        if not line.startswith("OBS "):
            continue
        fields = line.split()
        if len(fields) != 13:
            raise ValueError("malformed observation")
        _, tick, reset, in_valid, in_ready, iid, query, vector, threshold, ready, valid, oid, distance = fields
        observed += 1
        try:
            if int(tick) != observed or observed > scenario.cycles:
                raise ValueError("observation ticks are missing or out of order")
            reset, in_valid, in_ready, ready, valid = map(flag, (reset, in_valid, in_ready, ready, valid))
            if reset != (observed in scenario.reset) or ready != (observed not in scenario.stalled):
                raise ValueError("driver timeline disagrees with frozen scenario")
            offered = accepted < len(scenario.records) and scenario.records[accepted].offer <= observed and not reset
            if in_valid != offered:
                raise ValueError("driver input availability disagrees with frozen scenario")
            if reset:
                if in_ready or valid:
                    raise ValueError("handshake visible during reset")
                aborted += len(expected)
                expected.clear()
                held = None
                continue
            if held and not valid:
                raise ValueError("stalled result lost valid")
            if valid:
                output = int(oid, 16), int(distance, 16)
                if not expected or output != expected[0][:2]:
                    raise ValueError(f"wrong result {output}, expected {expected[0][:2] if expected else None}")
                if held and held != output:
                    raise ValueError("stalled payload changed")
                held = None if ready else output
                if ready:
                    _, _, when = expected.popleft()
                    latencies.append(observed - when)
                    completion = observed
            if offered:
                record = scenario.records[accepted]
                if tuple(int(value, 16) for value in (iid, query, vector, threshold)) != (
                    accepted, record.query, record.vector, record.threshold,
                ):
                    raise ValueError("observed input payload disagrees with frozen scenario")
                if in_ready:
                    distance = record.distance()
                    if distance <= record.threshold:
                        expected.append((accepted, distance, observed))
                    accepted += 1
                    completion = observed
        except ValueError as error:
            raise ValueError(f"{scenario.name}, cycle {observed}: {error}") from error
    if observed != scenario.cycles or expected:
        raise ValueError(f"{scenario.name}: incomplete trace or missing results")
    result = metrics(scenario, accepted, len(latencies), aborted, completion, latencies)
    for field, bound in scenario.limits.items():
        key, comparison = field.rsplit("_", 1)
        value = result[key]
        if (comparison == "max" and value > bound) or (comparison == "min" and value < bound):
            raise ValueError(f"{scenario.name}: {key}={value} violates {field}={bound}")
    return result
