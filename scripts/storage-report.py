#!/usr/bin/env python3
"""Reconcile accepted storage campaign results with the frozen workload contract."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy


METRIC = re.compile(r"^CONTRACT_METRIC (\w+) (\d+) (\d+) (\d+) (\d+) (\d+)$", re.M)


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_measurements(path):
    measurements = {}
    for name, *fields in METRIC.findall(path.read_text()):
        if name in measurements:
            raise ValueError(f"{path}: duplicate workload {name}")
        measurements[name] = tuple(map(int, fields))
    return measurements


def candidate_report(campaign, result, frozen_tools):
    attempt = campaign / "attempts" / result["attempt"]
    source = attempt / "source"
    for name, expected in result["source_hashes"].items():
        if file_hash(source / name) != expected:
            raise ValueError(f"source evidence changed: {attempt.name}/{name}")
    gds = campaign / result["gds"]
    if file_hash(gds) != result["gds_sha256"]:
        raise ValueError(f"GDS evidence changed: {attempt.name}")
    rtl_log = attempt / "sim.log"
    gate_log = attempt / "netlist-sim.log"
    rtl = read_measurements(rtl_log)
    gate = read_measurements(gate_log)
    if rtl != gate:
        raise ValueError(f"RTL and gate-level workload metrics differ: {attempt.name}")

    model = runpy.run_path(str(source / "model.py"))
    contract_path = source / "contract.json"
    contract = model["load_contract"](contract_path)
    model["validate_flow"](contract, source)
    suites = contract["workloads"]
    if set(rtl) != {suite["name"] for suite in suites}:
        raise ValueError(f"workload set differs from contract: {attempt.name}")
    if sum(fields[2] for fields in rtl.values()) != result["metrics"]["workload_cycles"]:
        raise ValueError(f"aggregate cycles differ from campaign: {attempt.name}")

    workloads = []
    for suite in suites:
        name = suite["name"]
        accepted, returned, cycles, p99, maximum = rtl[name]
        data = model["samples"](suite, source)
        matches = sum(sum(abs(x - y) for x, y in zip(q, v)) <= threshold for q, v, threshold in data)
        if accepted != suite["records"] or returned != matches:
            raise ValueError(f"record or match count differs from contract: {attempt.name}/{name}")
        if not (0 < cycles <= suite["cycles_max"] and 0 <= p99 <= maximum <= cycles):
            raise ValueError(f"invalid cycle evidence: {attempt.name}/{name}")
        if p99 > suite["p99_cycles_max"]:
            raise ValueError(f"p99 exceeds contract: {attempt.name}/{name}")

        period = contract["clock_period_ns"]
        baseline_bytes = accepted * contract["host_baseline_bytes_per_record"]
        result_bytes = returned * contract["host_result_bytes_per_match"]
        workloads.append({
            "name": name,
            "role": suite["role"],
            "accepted_records": accepted,
            "returned_records": returned,
            "cycles": cycles,
            "cycles_max": suite["cycles_max"],
            "records_per_second_at_target_clock": accepted * 1e9 / (cycles * period),
            "p99_cycles": p99,
            "p99_cycles_max": suite["p99_cycles_max"],
            "p99_ns_at_target_clock": p99 * period,
            "max_cycles": maximum,
            "estimated_host_baseline_payload_bytes": baseline_bytes,
            "estimated_host_result_payload_bytes": result_bytes,
            "estimated_host_payload_reduction_percent": 100 * (baseline_bytes - result_bytes) / baseline_bytes,
        })

    return {
        "attempt": attempt.name,
        "target_clock_period_ns": contract["clock_period_ns"],
        "contract_sha256": file_hash(contract_path),
        "gds_sha256": file_hash(gds),
        "rtl_log_sha256": file_hash(rtl_log),
        "netlist_log_sha256": file_hash(gate_log),
        "tools": frozen_tools,
        "physical_metrics": result["metrics"],
        "workloads": workloads,
    }


def pareto_attempts(candidates):
    # Lower is better for area, estimated power, and each workload's scan
    # cycles and p99. Keep ties to preserve traceability to both layouts.
    measurements = {}
    for candidate in candidates:
        physical = candidate["physical_metrics"]
        measurements[candidate["attempt"]] = [
            physical["instance_area_um2"], physical["estimated_power_uw"],
            *(workload[key] for workload in candidate["workloads"] for key in ("cycles", "p99_cycles")),
        ]
    return [
        attempt for attempt, values in measurements.items()
        if not any(
            all(left <= right for left, right in zip(other, values))
            and any(left < right for left, right in zip(other, values))
            for other in measurements.values()
        )
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path, help="storage campaign directory")
    parser.add_argument("--output", type=Path, help="write the JSON report to this file")
    args = parser.parse_args()
    try:
        summary = json.loads((args.campaign / "summary.json").read_text())
        recipe = json.loads((args.campaign / "campaign.json").read_text())
        if not summary["winner"]:
            raise ValueError("campaign has no passing candidate")
        candidates = [
            candidate_report(args.campaign, attempt, recipe["tools"])
            for attempt in summary["attempts"] if attempt["status"] == "passed"
        ]
        if len({candidate["contract_sha256"] for candidate in candidates}) != 1:
            raise ValueError("passing candidates do not share one contract")
        report = {
            "winner": summary["winner"],
            "objective": summary["objective"],
            "pareto_attempts": pareto_attempts(candidates),
            "candidates": candidates,
        }
        output = json.dumps(report, indent=2) + "\n"
        if args.output:
            args.output.write_text(output)
        else:
            print(output, end="")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"storage report: {error}\n")


if __name__ == "__main__":
    main()
