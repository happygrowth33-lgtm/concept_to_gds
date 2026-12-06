"""Yosys UltraScale+ mapping of original and FIX1 RTL, 1 and 4 engines. Logic estimate only."""
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETS = {"fix1_rev1": "../rtl/projections_parallel.v ../rtl/projections.v ../rtl/ffn_gearbox34.v ../rtl/ffn_act_store.v ../rtl/kv_q8_block.v",
        "pipeline200": "rtl/projections_parallel.v rtl/projections.v rtl/ffn_gearbox34.v rtl/ffn_act_store.v rtl/kv_q8_block.v"}
out = []
for name, files in SETS.items():
    for lanes in (1, 4):
        raw = f"build/map-{name}-{lanes}.json"
        cmds = [f"read_verilog {files}", f"chparam -set LANES {lanes} projections_parallel",
                "synth_xilinx -family xcup -flatten -top projections_parallel -noiopad -noclkbuf",
                "check -assert", f"tee -o {raw} stat -json"]
        with (HERE / f"build/map-{name}-{lanes}.log").open("w") as f:
            subprocess.run(["yosys", "-Q", "-p", "; ".join(cmds)], cwd=HERE, stdout=f,
                           stderr=subprocess.STDOUT, check=True)
        c = json.loads((HERE / raw).read_text())["design"]["num_cells_by_type"]
        rec = {"rtl": name, "engines": lanes, "DSP48E2": c.get("DSP48E2", 0),
               "flip_flops": sum(v for k, v in c.items() if k.startswith("FD")),
               "LUT1_to_LUT6": sum(c.get(f"LUT{k}", 0) for k in range(1, 7)),
               "distributed_ram_cells": sum(v for k, v in c.items() if k.startswith("RAM") and not k.startswith("RAMB")),
               "CARRY8": c.get("CARRY8", 0), "MUXF": sum(v for k, v in c.items() if k.startswith("MUXF")),
               "block_ram": sum(v for k, v in c.items() if k.startswith("RAMB")), "cells": c}
        out.append(rec)
        print({k: v for k, v in rec.items() if k != "cells"}, flush=True)
(HERE / "mapped.json").write_text(json.dumps(out, indent=2) + "\n")
