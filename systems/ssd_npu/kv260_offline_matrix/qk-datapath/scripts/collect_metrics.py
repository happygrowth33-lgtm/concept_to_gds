#!/usr/bin/env python3
"""Archive what was actually measured into one JSON file.

Reads simulator logs, Yosys stat output, generator accuracy files and any
Vivado OOC metrics found under the build directory. Anything missing is
recorded as missing; nothing is estimated.
"""
import argparse
import glob
import json
import os
import re
import subprocess

GROUPS = {
    "lut": re.compile(r"^LUT[1-6]$"),
    "ff": re.compile(r"^FD[RSCP]E$"),
    "dsp": re.compile(r"^DSP48E[12]$"),
    "carry": re.compile(r"^CARRY[48]$"),
    "lutram": re.compile(r"^RAM\d+.*$"),
    "bram": re.compile(r"^RAMB\d+.*$"),
    "srl": re.compile(r"^SRL.*$"),
    "muxf": re.compile(r"^MUXF[789]$"),
}


def tool_version(cmd):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        text = (out.stdout or out.stderr).strip().splitlines()
        return text[0] if text else None
    except (OSError, subprocess.SubprocessError):
        return None


def yosys_cells(path):
    with open(path) as fh:
        text = fh.read()
    data = json.loads(text[text.index("{"):])
    node = data.get("design") or next(iter(data.get("modules", {}).values()), {})
    cells = node.get("num_cells_by_type", {})
    summary = {name: 0 for name in GROUPS}
    for cell, count in cells.items():
        for name, pat in GROUPS.items():
            if name == "lutram" and GROUPS["bram"].match(cell):
                continue
            if pat.match(cell):
                summary[name] += count
    return {"summary": summary, "cells": cells}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build", default="build")
    ap.add_argument("--out", default="results/metrics.json")
    args = ap.parse_args()

    result = {
        "scope": "QK dot-product unit only; not complete attention",
        "tools": {
            "iverilog": tool_version(["iverilog", "-V"]),
            "verilator": tool_version(["verilator", "--version"]),
            "yosys": tool_version(["yosys", "-V"]),
        },
        "simulation": {},
        "accuracy": {},
        "yosys_synth_xilinx": {},
        "vivado_ooc": {},
        "missing": [],
    }

    for path in sorted(glob.glob(os.path.join(args.build, "sim_*.log"))):
        with open(path) as fh:
            lines = [ln.strip() for ln in fh if ln.startswith("RESULT")]
        result["simulation"][os.path.basename(path)] = lines[-1] if lines else "NO RESULT LINE"
    if not result["simulation"]:
        result["missing"].append("simulation logs")

    for path in sorted(glob.glob(os.path.join(args.build, "vec_p*", "accuracy.json"))):
        with open(path) as fh:
            result["accuracy"][os.path.basename(os.path.dirname(path))] = json.load(fh)
    if not result["accuracy"]:
        result["missing"].append("accuracy.json")

    for path in sorted(glob.glob(os.path.join(args.build, "yosys_p*", "stat.json"))):
        name = os.path.basename(os.path.dirname(path))
        try:
            result["yosys_synth_xilinx"][name] = yosys_cells(path)
        except (ValueError, KeyError) as exc:
            result["yosys_synth_xilinx"][name] = {"error": str(exc)}
    if not result["yosys_synth_xilinx"]:
        result["missing"].append("yosys stat")

    for path in sorted(glob.glob(os.path.join(args.build, "vivado_*", "metrics.json"))):
        with open(path) as fh:
            result["vivado_ooc"][os.path.basename(os.path.dirname(path))] = json.load(fh)
    if not result["vivado_ooc"]:
        result["missing"].append("vivado OOC runs (owner-scheduled)")

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as fh:
        json.dump(result, fh, indent=2, sort_keys=True)
    print("wrote", args.out, "missing:", result["missing"] or "nothing")


if __name__ == "__main__":
    main()
