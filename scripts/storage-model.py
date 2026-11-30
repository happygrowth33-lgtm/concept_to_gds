#!/usr/bin/env python3
"""Predict storage pipeline service and compare with RTL for known architectures."""
import argparse
import json
from pathlib import Path
import re
import runpy

from campaign import ROOT, digest


def predict(matches, depth, period, stalls, cycle_cap):
    # Earlier stages carry work. The final stage carries matches only.
    stages = [None] * depth
    accepted = 0
    outstanding = sum(matches)
    latencies = []
    for cycle in range(1, cycle_cap + 1):
        downstream = (cycle - 1) % period >= stalls
        if downstream and stages[-1] is not None:
            latencies.append(cycle - stages[-1][1])
            outstanding -= 1

        ready = [False] * depth
        for stage in reversed(range(depth)):
            ready[stage] = stages[stage] is None or downstream
            downstream = ready[stage]

        for stage in reversed(range(1, depth)):
            if ready[stage]:
                entry = stages[stage - 1]
                stages[stage] = entry if stage < depth - 1 or (entry and entry[0]) else None
        if ready[0]:
            entry = None
            if accepted < len(matches):
                match = matches[accepted]
                entry = (match, cycle) if depth > 1 or match else None
                accepted += 1
            stages[0] = entry

        if accepted == len(matches) and outstanding == 0:
            rank = (99 * len(latencies) + 99) // 100
            return {"cycles": cycle, "p99_cycles": sorted(latencies)[rank - 1] if rank else 0}
    raise ValueError("analytical estimate exceeds cycle budget")


def compare(campaign, predictions):
    frozen = campaign / "seed"
    template = "storage_filter.v"
    architectures = {
        digest(frozen / "rtl" / template): "single_stage",
        digest(frozen / "variants/pipelined" / template): "pipelined",
    }
    summary = json.loads((campaign / "summary.json").read_text())
    reconciled = []
    for attempt in summary["attempts"]:
        if attempt["status"] != "passed":
            continue
        rtl = {name: sha for name, sha in attempt["source_hashes"].items() if name.startswith("rtl/")}
        architecture = architectures.get(rtl.get(f"rtl/{template}")) if len(rtl) == 1 else None
        if not architecture:
            continue
        log = campaign / "attempts" / attempt["attempt"] / "sim.log"
        measured = {}
        for name, cycles, tail in re.findall(
            r"^CONTRACT_METRIC (\w+) \d+ \d+ (\d+) (\d+) \d+$", log.read_text(), re.M,
        ):
            measured[name] = {"cycles": int(cycles), "p99_cycles": int(tail)}
        expected = predictions[architecture]
        if set(measured) != set(expected):
            raise ValueError(f"{attempt['attempt']} measured a different workload set")
        reconciled.append({
            "attempt": attempt["attempt"],
            "architecture": architecture,
            "rtl_minus_model_cycles": {
                name: {key: measured[name][key] - metrics[key] for key in metrics}
                for name, metrics in expected.items()
            },
        })
    return reconciled


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, help="compare predictions with an existing storage campaign")
    args = parser.parse_args()
    try:
        design = args.campaign / "seed" if args.campaign else ROOT / "designs/storage_filter"
        model = runpy.run_path(str(design / "model.py"))
        contract = model["load_contract"](design / "contract.json")
        model["validate_flow"](contract, design)
        predictions = {"single_stage": {}, "pipelined": {}}
        for suite in contract["workloads"]:
            samples = model["samples"](suite, design)
            matches = [sum(abs(a - b) for a, b in zip(q, v)) <= limit for q, v, limit in samples]
            for name, depth in (("single_stage", 1), ("pipelined", 2)):
                predictions[name][suite["name"]] = predict(
                    matches, depth, suite["stall_period"], suite["stall_cycles"], suite["cycles_max"],
                )
        report = {"predicted": predictions}
        if args.campaign:
            report["comparison"] = compare(args.campaign, predictions)
        print(json.dumps(report, indent=2))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"storage model: {error}\n")


if __name__ == "__main__":
    main()
