#!/usr/bin/env python3
"""Run the independent writeback integration bench against a frozen RTL directory."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def main():
    p = argparse.ArgumentParser()
    p.add_argument("rtl", type=Path)
    p.add_argument("vectors", type=Path)
    p.add_argument("new_run", type=Path)
    p.add_argument("--seed", type=int, action="append", default=[])
    p.add_argument("--case", action="append", default=[])
    p.add_argument("--timeout", type=int, default=35)
    args = p.parse_args()
    cases = json.loads((args.vectors / "manifest.json").read_text())["cases"]
    cases = [v for v in cases if not args.case or v["case"] in args.case]
    sources = sorted(args.rtl.glob("*.v"))
    bench = Path(__file__).with_name("pfl_dma_tb.sv").resolve()
    if not cases or not (args.rtl / "kv260_live_prefill.v").is_file():
        raise ValueError("Need frozen RTL and a known fixture")
    args.new_run.mkdir()
    manifest = {"simulator": subprocess.run(["iverilog", "-V"], capture_output=True,
                                            text=True, check=True).stdout.splitlines()[0],
                "sources": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                            for path in [bench, *sources]}, "cases": []}
    for case in cases:
        name = case["case"]
        data = args.vectors / name
        table = args.new_run / name
        table.mkdir()
        sim = table / "test.vvp"
        compile_cmd = ["iverilog", "-g2012", "-s", "pfl_dma_tb", "-o", str(sim),
                       f"-Ppfl_dma_tb.ROWS={case['rows']}", f"-Ppfl_dma_tb.BATCH={case['batch']}",
                       str(bench), *map(str,sources)]
        compile_result = subprocess.run(compile_cmd, text=True, capture_output=True, timeout=45)
        (table/"compile.log").write_text(compile_result.stdout+compile_result.stderr)
        if compile_result.returncode:
            raise RuntimeError(f"{name}: compilation failure: {compile_result.stderr}")
        input_file, result_file = data/"input.hex", data/"result.hex"
        for seed in args.seed or [51269, 34877]:
            command = ["vvp", str(sim), f"+ddr={input_file}", f"+q40={result_file}", f"+seed={seed}"]
            full = case["rows"] == 4096
            if full:
                command.append("+full")
            result = subprocess.run(command, text=True, capture_output=True, timeout=args.timeout)
            path = table / f"seed-{seed}.log"
            path.write_text(result.stdout + result.stderr)
            manifest["cases"].append({"case": name, "seed": seed, "rows": case["rows"],
                                      "batch": case["batch"], "status": result.returncode,
                                      "raw_stdout_sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
            if (result.returncode or result.stdout.count("PASS DMA ") != (1 if full else 2)
                    or (not full and "PASS final BRESP" not in result.stdout)):
                (args.new_run/"result.json").write_text(json.dumps(manifest,indent=2)+"\n")
                raise RuntimeError(f"{name}/{seed}: {result.stdout}{result.stderr}")
    (args.new_run/"result.json").write_text(json.dumps(manifest,indent=2)+"\n")
    print(json.dumps(manifest,indent=2))


if __name__=="__main__":
    main()
