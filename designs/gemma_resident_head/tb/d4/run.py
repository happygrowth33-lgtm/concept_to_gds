"""Rebuild pinned native fixtures, run each ablation, and score private offline evidence."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

p=argparse.ArgumentParser(description=__doc__)
for name in ("output","stage","campaign","gguf","tensor_manifest","projections","native_index","native_capture","board_gelu"):
    p.add_argument(name,type=lambda s:Path(s).resolve())
a=p.parse_args()
if not __debug__:
    raise RuntimeError("fixture and build validation require Python assertions")
os.umask(0o077)
a.output.mkdir(mode=0o700)
here=Path(__file__).resolve().parent
fixtures=a.output/"rebuilt-fixtures"
with (a.output/"native-provenance.json").open("x") as log:
    subprocess.run([sys.executable,here.parent/"ffn_fixtures.py",a.gguf,a.tensor_manifest,a.projections,a.native_index,
                    a.native_capture,a.stage/"deck.json",fixtures],stdout=log,check=True)
for v in ("img03","legal2","d4c","d4d","both"):
    target=a.output/v
    subprocess.run([sys.executable,here/"build.py",a.stage,a.campaign,target,v],check=True)
    for mode in ("lat24","hostile24"):
        with (target/(mode+".csv")).open("x") as out:
            command=[target/"obj/Vgemma_resident_head",a.projections,fixtures,"normal"]
            child=subprocess.run(command,cwd=target,stdout=out,env={**os.environ,"FFN_TIMING":mode})
        if child.returncode:
            (a.output/(v+".rc")).write_text(str(child.returncode)+"\n")
            child.check_returncode()
    (a.output/(v+".rc")).write_text("0\n")
with (a.output/"summary.json").open("x") as output:
    subprocess.run([sys.executable,here/"score.py",a.output,fixtures,a.projections,a.stage,a.board_gelu],stdout=output,check=True)
