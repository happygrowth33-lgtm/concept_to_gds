#!/usr/bin/env python3
"""Create the five-entry bounded command ROM and run the actual coupled endpoints."""
import argparse
import subprocess
from pathlib import Path
import shutil

TB = Path(__file__).resolve().parent

def run(stage, out, mode):
    out.mkdir()
    for name in ("gelu_groups.hex","gelu_shapes.hex"):
        shutil.copy2(stage/"memory"/name,out/name)
    subprocess.run(["python3",TB/"make_cut.py",out/"head_cut_test.sv"],check=True)
    spec=(stage/"include/deck.vh").read_text().replace("10'd545","10'd4").replace("10'd542","10'd4")
    (out/"deck.vh").write_text(spec)
    # Relative region upper nibble resolves through the original decoder.
    start=[1,0,0,0,0x10000000,0,0,0,0,0]
    embed=[2,0,0,0,0x20001000,0,0,0x60001000,688,2560]
    lm=[14,0,640,8,0x20001000,0x30000000,0,0x60003000,6128,4]
    (out/"deck.hex").write_text("".join("".join(f"{w:08x}" for w in reversed(op))+"\n" for op in (start,embed,lm,embed,lm)))
    # The production ROM parameter resolves its header beside its RTL. Stage just
    # this source with bounded deck.vh to make the include lookup unambiguous.
    decoder=next((stage/"rtl").glob("*_gemma_decoder.v"))
    (out/"gemma_decoder.v").write_bytes(decoder.read_bytes())
    sources=[s for s in sorted((stage/"rtl").iterdir()) if s!=decoder and s.suffix in (".sv",".v") and s.name!="gemma_resident_top.v"]
    cmd=["verilator","--binary","--timing","--build","-j","2","--top-module","scheduled_tb","-Wno-fatal"]
    if mode=="dual": cmd.append("+define+GEMMA_DUAL_HEAD")
    cmd+=["-I"+str(out),"-I"+str(stage/"include"),str(TB/"scheduled_tb.sv"),"head_cut_test.sv","gemma_decoder.v",*sources]
    with (out/"build.log").open("w") as log:subprocess.run(cmd,cwd=out,stdout=log,stderr=subprocess.STDOUT,check=True)
    profiles=[(4000,0)] if mode=="single" else [(2500,0),(2500,731),(3000,1177),(3000,0)]
    for half,phase in profiles:
        with (out/f"test-{2*half}-{phase}.log").open("w") as log:
            subprocess.run([out/"obj_dir/Vscheduled_tb",f"+half={half}",f"+phase={phase}"],cwd=out,stdout=log,stderr=subprocess.STDOUT,check=True)

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("stage", type=Path)
    ap.add_argument("build", type=Path)
    ap.add_argument("mode", choices=["single","dual"])
    a=ap.parse_args()
    run(a.stage.resolve(),a.build.resolve(),a.mode)
