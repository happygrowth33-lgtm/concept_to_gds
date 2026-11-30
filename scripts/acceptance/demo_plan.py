"""Generate a public synthetic concept and two release-replay scenarios."""
import argparse
import json
from pathlib import Path
from random import Random


def write(path, value):
    with path.open("x") as stream:
        json.dump(value, stream, indent=2)
        stream.write("\n")


def workloads(destination):
    rng = Random(40217)
    mixed = []
    for index in range(110):
        query = [rng.randrange(-128, 128) for _ in range(8)]
        vector = [rng.randrange(-128, 128) for _ in range(8)]
        threshold = (700, 900, 2040, 460)[index % 4]
        mixed.append({
            "offer": 2 + index + index // 5, "query": query, "vector": vector,
            "threshold": threshold,
        })
    write(destination / "mixed.json", {
        "cycles": 280, "reset_cycles": [1],
        "sink_stalls": [[13, 18], [31, 41], [68, 74], [109, 123], [144, 151]],
        "records": mixed,
    })

    recovery = [
        {"offer": index + 2, "query": [-128] * 8, "vector": [127] * 8, "threshold": 2040}
        for index in range(68)
    ]
    write(destination / "recovery.json", {
        "cycles": 155, "reset_cycles": [1, 27], "sink_stalls": [[22, 40], [60, 66]],
        "records": recovery,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    args.destination.mkdir(parents=True)
    workloads(args.destination)
    write(args.destination / "plan.json", {
        "concept": "Reduce host payload for AI embedding retrieval by filtering vectors near stored data.",
        "boundary": "Exact INT8 L1 threshold filter on a ready/valid controller link.",
        "design": "storage_filter", "scope": "research_gds", "objective": "area",
        "holdout": [
            {"name": "mixed_sink", "file": "mixed.json", "completion_cycles_max": 230,
             "p99_cycles_max": 20, "retired_min": 45, "aborted_min": 0},
            {"name": "reset_recovery", "file": "recovery.json", "completion_cycles_max": 128,
             "p99_cycles_max": 20, "retired_min": 60, "aborted_min": 1},
        ],
    })


if __name__ == "__main__":
    main()
