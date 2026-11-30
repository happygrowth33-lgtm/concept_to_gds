#!/usr/bin/env python3
"""Simulate representative Gemma 3 270M tiles and count batch-1 decode cycles."""
import argparse
from contextlib import redirect_stdout
import hashlib
import json
from math import ceil
from pathlib import Path
from random import Random
import re
import runpy
import subprocess

from campaign import ROOT


# Google DeepMind Gemma3_270M, gemma/gm/nn/_gemma.py.
LAYERS, WIDTH, FFN, HEADS, HEAD_DIM, VOCAB = 18, 640, 2048, 4, 256, 262144
LOCAL_LAYERS, GLOBAL_LAYERS, WINDOW = 15, 3, 512
CONTEXTS = (128, 512, 2048)


def measure(output, source, netlist, cells, reductions):
    model = runpy.run_path(str(source / "model.py"))
    rng = Random(270)
    cases = [(rows, k) for rows in (1, 4) for k in reductions]
    with (output / "vectors.txt").open("w") as stream, redirect_stdout(stream):
        model["emit"](0)
        for rows, k in cases:
            model["emit"](3, k + 4)
            left = model["random_matrix"](rows, k, rng) + [[0] * k for _ in range(4 - rows)]
            right = model["random_matrix"](k, 4, rng)
            model["transaction"](left, right, lambda: 0)
            model["emit"](4)

    bench = (source / "tb/gemm_tile_tb.v").read_text()
    bench = bench.replace("workloads != 4", f"workloads != {len(cases)}")
    bench = bench.replace("workload_cycles = workload_cycles + elapsed;",
                          '$display("TILE_CYCLES=%0d", elapsed);\n'
                          "                    workload_cycles = workload_cycles + elapsed;")
    instrumented = output / "gemm_tile_tb.v"
    instrumented.write_text(bench)

    measurements = {}
    for name, files in (("rtl", sorted((source / "rtl").glob("*.v"))),
                        ("netlist", [cells, netlist])):
        executable = output / f"{name}.vvp"
        subprocess.run(["iverilog", "-g2012", "-s", "gemm_tile_tb", "-o", str(executable),
                        *map(str, files), str(instrumented)], check=True)
        run = subprocess.run(["vvp", str(executable), f"+vectors={output / 'vectors.txt'}"],
                             text=True, stdout=subprocess.PIPE)
        (output / f"{name}.log").write_text(run.stdout)
        run.check_returncode()
        cycles = list(map(int, re.findall(r"^TILE_CYCLES=(\d+)$", run.stdout, re.M)))
        if len(cycles) != len(cases):
            raise ValueError(f"{name} did not report each measured case")
        measurements[name] = dict(zip(cases, cycles))
    if measurements["rtl"] != measurements["netlist"]:
        raise ValueError("RTL and mapped-netlist cycles differ")
    return measurements["rtl"]


def estimate(measured, context, clock_hz):
    def gemv(k, outputs):
        return ceil(outputs / 4) * measured[1, k]

    def attention(length):
        # Pack all four query heads into the four rows. The heads share K/V.
        scores = ceil(length / 4) * measured[4, HEAD_DIM]
        weighted_values = ceil(HEAD_DIM / 4) * measured[4, length]
        return scores + weighted_values

    qkv = gemv(WIDTH, HEADS * HEAD_DIM) + 2 * gemv(WIDTH, HEAD_DIM)
    projection = gemv(HEADS * HEAD_DIM, WIDTH)
    mlp = 2 * gemv(WIDTH, FFN) + gemv(FFN, WIDTH)
    breakdown = {
        "transformer_projections_and_mlp": LAYERS * (qkv + projection + mlp),
        "attention_matmul": LOCAL_LAYERS * attention(min(context, WINDOW)) + GLOBAL_LAYERS * attention(context),
        "vocabulary_projection": gemv(WIDTH, VOCAB),
    }
    cycles = sum(breakdown.values())
    return {"context_tokens": context, "cycles_per_token": cycles,
            "matrix_seconds_per_token": cycles / clock_hz,
            "matrix_only_tokens_per_second": clock_hz / cycles, "breakdown": breakdown}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, default=ROOT / "build/campaigns/npu-final")
    parser.add_argument("--output", type=Path, default=ROOT / "build/gemma-npu-throughput")
    args = parser.parse_args()
    campaign, output = args.campaign.resolve(), args.output.resolve()
    summary = json.loads((campaign / "summary.json").read_text())
    attempt = next(item for item in summary["attempts"] if item["attempt"] == summary["winner"])
    if attempt["status"] != "passed":
        raise ValueError("campaign winner must have passed")
    directory = campaign / "attempts" / attempt["attempt"]
    source = directory / "source"
    netlist = (campaign / attempt["gds"]).with_name("6_final.v")
    cells = directory / "eda/verify/gemm_tile/functional-cells.v"
    period = float(re.search(r"create_clock.* -period ([\d.]+)", (source / "constraint.sdc").read_text())[1])
    reductions = sorted({*CONTEXTS, WIDTH, FFN, HEAD_DIM, HEADS * HEAD_DIM})
    output.mkdir(parents=True, exist_ok=True)
    measured = measure(output, source, netlist, cells, reductions)
    report = {
        "model": "Gemma 3 270M",
        "candidate": attempt["attempt"],
        "netlist_sha256": hashlib.sha256(netlist.read_bytes()).hexdigest(),
        "clock_hz": 1e9 / period,
        "rtl_and_netlist_cycles": [
            {"active_rows": rows, "k": k, "cycles": cycles} for (rows, k), cycles in measured.items()
        ],
        "decode": [estimate(measured, context, 1e9 / period) for context in CONTEXTS],
    }
    rendered = json.dumps(report, indent=2) + "\n"
    (output / "report.json").write_text(rendered)
    print(rendered, end="")


if __name__ == "__main__":
    main()
