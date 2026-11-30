"""Compile the storage contract into vectors and an executable score oracle."""
import argparse
import json
from pathlib import Path
from random import Random
import re


def positive_int(value):
    return type(value) is int and value > 0


def load_contract(path):
    contract = json.loads(path.read_text())
    for key in ("version", "vector_lanes", "lane_bits"):
        if not positive_int(contract[key]):
            raise ValueError(f"invalid integer: {key}")
    if (contract["version"], contract["vector_lanes"], contract["lane_bits"]) != (1, 8, 8):
        raise ValueError("unsupported contract version or port geometry")
    for key in ("clock_period_ns", "host_baseline_bytes_per_record", "host_result_bytes_per_match"):
        if not positive_int(contract[key]):
            raise ValueError(f"invalid integer: {key}")
    workloads = contract["workloads"]
    if not workloads or len({item["name"] for item in workloads}) != len(workloads):
        raise ValueError("workload names must be unique")
    for item in workloads:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", item["name"]):
            raise ValueError("invalid workload name")
        if item["role"] not in ("search", "evaluation", "directed"):
            raise ValueError("invalid workload role")
        for key in ("records", "stall_period", "cycles_max", "p99_cycles_max"):
            if not positive_int(item[key]):
                raise ValueError(f"invalid integer: {key}")
        if type(item["stall_cycles"]) is not int or not (0 <= item["stall_cycles"] < item["stall_period"]):
            raise ValueError("invalid sink schedule")
        if item["records"] > 4096 or item["cycles_max"] > 4095:
            raise ValueError("workload exceeds scoreboard capacity")
        if "trace" in item:
            if not re.fullmatch(r"[A-Za-z0-9_-]+\.jsonl", item["trace"]):
                raise ValueError("trace must name a JSONL file under traces/")
        elif item["name"] not in ("boundary", "sparse_scan", "dense_scan", "stalled_sink"):
            raise ValueError("workload needs a trace or a built-in suite name")
        elif type(item["seed"]) is not int:
            raise ValueError("synthetic workload needs an integer seed")
    return contract


def pack(vector):
    return sum((value & 255) << (8 * lane) for lane, value in enumerate(vector))


def boundary_cases():
    low = [-128] * 8
    high = [127] * 8
    zeros = [0] * 8
    for query, vector in (
        (low, high), (high, low), (zeros, zeros),
        ([-128, 127, -1, 0, 1, -22, 33, 72], [127, -128, 1, -1, 0, 22, -33, -72]),
    ):
        distance = sum(abs(x - y) for x, y in zip(query, vector))
        for threshold in (max(0, distance - 1), distance, distance + 1):
            yield query, vector, threshold


def read_trace(path):
    with path.open() as stream:
        for line_number, line in enumerate(stream, 1):
            record = json.loads(line)
            query, vector, threshold = (record[key] for key in ("query", "vector", "threshold"))
            for lanes in (query, vector):
                if not isinstance(lanes, list) or len(lanes) != 8 or any(
                    type(value) is not int or not -128 <= value <= 127 for value in lanes
                ):
                    raise ValueError(f"{path.name}:{line_number}: expected eight signed INT8 lanes")
            if type(threshold) is not int or not 0 <= threshold <= 2047:
                raise ValueError(f"{path.name}:{line_number}: threshold must be unsigned INT11")
            yield query, vector, threshold


def samples(item, design_dir):
    if "trace" in item:
        return list(read_trace(design_dir / "traces" / item["trace"]))
    if item["name"] == "boundary":
        return list(boundary_cases())

    rng = Random(item["seed"])
    query = [rng.randrange(-128, 128) for _ in range(8)]
    result = []
    for index in range(item["records"]):
        vector = [rng.randrange(-128, 128) for _ in range(8)]
        if item["name"] == "sparse_scan":
            # Construct a controlled-selectivity scan, then score it independently.
            if index % 8 == 0:
                vector = query[:]
            elif vector == query:
                vector[0] = 127 if query[0] != 127 else -128
            threshold = 0
        elif item["name"] == "dense_scan":
            threshold = 2040
        else:
            threshold = rng.randrange(350, 1051)
        result.append((query, vector, threshold))
    return result


def validate_flow(contract, design_dir):
    targets = json.loads((design_dir / "targets.json").read_text())
    if targets["workload_cycles_max"] != sum(item["cycles_max"] for item in contract["workloads"]):
        raise ValueError("campaign cycle budget must equal the sum of the contract workloads")
    period = contract["clock_period_ns"]
    timing = (design_dir / "constraint.sdc").read_text()
    clock = re.findall(r"^create_clock\b[^\n]* -period ([0-9.]+)\b", timing, re.M)
    if clock != [str(period)]:
        raise ValueError("constraint.sdc clock must match the contract")
    config = (design_dir / "config.mk").read_text()
    if not re.search(rf"^export ABC_CLOCK_PERIOD_IN_PS = {period * 1000}$", config, re.M):
        raise ValueError("config.mk synthesis clock must match the contract")


def emit(contract, design_dir):
    workloads = contract["workloads"]
    print(len(workloads))
    for item in workloads:
        name = item["name"]
        data = samples(item, design_dir)
        if len(data) != item["records"]:
            raise ValueError(f"record count mismatch for {name}")
        print(name, len(data), item["stall_period"], item["stall_cycles"],
              item["cycles_max"], item["p99_cycles_max"])
        for record_id, (query, vector, threshold) in enumerate(data):
            distance = sum(abs(x - y) for x, y in zip(query, vector))
            print(f"{pack(query):016x} {pack(vector):016x} {record_id} "
                  f"{threshold} {int(distance <= threshold)} {distance}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-only", action="store_true",
                        help="run the identical frozen suite on the mapped netlist")
    parser.parse_args()
    design_dir = Path(__file__).parent
    contract = load_contract(design_dir / "contract.json")
    validate_flow(contract, design_dir)
    emit(contract, design_dir)
