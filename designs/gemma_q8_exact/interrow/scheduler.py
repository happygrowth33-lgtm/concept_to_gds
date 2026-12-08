#!/usr/bin/env python3
"""Replay the staged native scheduler against R39 absolute memory on the candidate's single RTL change."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from bench import D,digest
QUALIFIED="e91cc8db5e3f880bbf3c7858d60a37bf649aef8c"
STAGE="dbb58cf603736ca0773ea152151830b05fd845fb00479f58dacdd3f47646a3c9"

def run(args):
    os.setpriority(os.PRIO_PROCESS,0,20)
    out,stage,bench,proj,fixtures,head=(x.resolve() for x in vars(args).values())
    if digest(stage/"SHA256SUMS")!=STAGE:raise ValueError("R38 original-200 stage")
    if subprocess.check_output(["git","-C",bench,"rev-parse","HEAD"],text=True).strip()!=QUALIFIED:
        raise ValueError("D4e verification checkout")
    if subprocess.check_output(["git","-C",bench,"status","--porcelain","--untracked-files=no"]):raise ValueError("Dirty verification checkout")
    out.mkdir();sim=out/"fixture";shutil.copytree(stage,sim)
    sums={}
    for row in (stage/"SHA256SUMS").read_text().splitlines():
        sha,name=row.split(maxsplit=1);sums[name]=sha
        if sha!=digest(sim/name):raise ValueError(name)
    staged={"rtl/049_gemma_q8_exact.sv":D/"gemma_q8_exact/rtl/gemma_q8_exact.sv",
            "rtl/050_pfl_exact_rows.sv":D/"gemma_q8_exact/rtl/pfl_exact_rows.sv"}
    for name,source in staged.items():shutil.copyfile(source,sim/name)
    meta=sim/"source-manifest.json";m=json.loads(meta.read_text())
    for name in staged:m["rtl_input_sha256"][Path(name).name]=digest(sim/name)
    m["scope"]="bounded simulation only"
    meta.write_text(json.dumps(m,indent=2)+"\n")
    for name in (*staged,"source-manifest.json"):sums[name]=digest(sim/name)
    (sim/"SHA256SUMS").write_text("".join(f"{sha}  {name}\n" for name,sha in sums.items()))
    tier=bench/"designs/gemma_decoder/dual_head/tiers"
    subprocess.run([sys.executable,tier/"replay.py",sim,out/"replay",proj,fixtures,head],check=True)
    old=json.loads((tier/"results/qualification.json").read_text())["scheduler"]["original-200"]
    new=json.loads((out/"replay/result.json").read_text())
    if new["witness_sha256"]!=old["witness_sha256"]:raise ValueError("AXI/native scheduled witness changed")
    (out/"paired.json").write_text(json.dumps({"base":old,"overlap":new},indent=2)+"\n")

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("out","stage","bench","proj","fixtures","head"):p.add_argument(n,type=Path)
    run(p.parse_args())
