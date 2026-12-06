#!/usr/bin/env python3
"""Run every case-method-seed combination serially and persist raw runner responses."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

BENCH_ROOT = Path(__file__).resolve().parent
PHASE = os.environ.get("MATRIX_PHASE", "1")
if PHASE not in ("1", "2"):
    raise ValueError("MATRIX_PHASE must be 1 or 2")
ROOT = BENCH_ROOT if PHASE == "1" else BENCH_ROOT / "phase2"
METHODS = ("H0", "HC", "HA") if PHASE == "1" else ("H0", "H1", "H2")
SEEDS = (17, 29, 43) if PHASE == "1" else (53, 71, 89)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs_ok():
    manifest = ROOT / "inputs.sha256"
    for line in manifest.read_text().splitlines():
        expected, name = line.split("  ", 1)
        if digest(ROOT / name) != expected:
            raise ValueError(f"Frozen input differs: {name}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("destination", type=Path, help="new directory for results")
    out = ap.parse_args().destination.resolve()
    inputs_ok()
    cases = json.loads((ROOT / "panel/blind.json").read_text())["cases"]
    out.mkdir(parents=True, exist_ok=False)
    errors = 0
    total = 0
    start = time.monotonic()
    with (out / "cells.jsonl").open("w") as rows:
        for index, case in enumerate(cases):
            rtl = ROOT / "panel" / case["rtl"]
            if digest(rtl) != case["sha256"]:
                raise ValueError(f"RTL differs: {case['id']}")
            for seed_index, seed in enumerate(SEEDS):
                # Rotate the launch order across methods to distribute host warm-up.
                offset = (index + seed_index) % len(METHODS)
                for method in METHODS[offset:] + METHODS[:offset]:
                    argv = [sys.executable, str(BENCH_ROOT / "bench/runner.py"), "--design", case["design"],
                            "--rtl", str(rtl), "--policy", f"policies/{method}.json",
                            "--seed", str(seed)]
                    before = time.monotonic()
                    proc = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
                    elapsed = time.monotonic() - before
                    try:
                        result = json.loads(proc.stdout)
                    except ValueError:
                        result = {"status": "error", "stdout": proc.stdout}
                    row = {"id": case["id"], "design": case["design"], "method": method,
                           "seed": seed, "returncode": proc.returncode,
                           "host_seconds": elapsed, "result": result}
                    if proc.stderr.strip():
                        row["stderr"] = proc.stderr
                    errors += int(proc.returncode != 0 or result.get("status") not in ("pass", "fail"))
                    rows.write(json.dumps(row, separators=(",", ":")) + "\n")
                    rows.flush()
                    total += 1
    wall = time.monotonic() - start
    meta = {"cells": total, "errors": errors, "serial_matrix_seconds": wall,
            "python": sys.version, "os": platform.platform(), "machine": platform.machine(),
            "iverilog": subprocess.run(["iverilog", "-V"], capture_output=True, text=True).stdout.splitlines()[0],
            "vvp": subprocess.run(["vvp", "-V"], capture_output=True, text=True).stderr.splitlines()[0],
            "input_manifest_sha256": digest(ROOT / "inputs.sha256")}
    (out / "host.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps(meta))
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
