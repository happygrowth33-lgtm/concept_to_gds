#!/usr/bin/env python3
"""Reject missing or damaged physical BD checks before creating any stage output."""
import argparse
import shutil
import subprocess
from pathlib import Path

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source",type=Path);ap.add_argument("scalar_stage",type=Path);ap.add_argument("build",type=Path)
    args=ap.parse_args()
    src,scalar,out=map(Path.resolve,(args.source,args.scalar_stage,args.build))
    out.mkdir()
    for case in ("missing","corrupt"):
        copy=out/case/"dual_head";copy.mkdir(parents=True)
        for row in (src/"candidate-source.sha256").read_text().splitlines():
            _,name=row.split(maxsplit=1)
            (copy/name).parent.mkdir(exist_ok=True)
            shutil.copy2(src/name,copy/name)
        for name in ("stage.py","candidate-source.sha256"):
            shutil.copy2(src/name,copy/name)
        target=copy/"bd_clock_checks.tcl"
        if case=="missing":
            target.unlink()
        else:
            with target.open("a") as f:f.write("\n# changed digest\n")
        requested=out/case/"stage"
        p=subprocess.run(["python3",copy/"stage.py",scalar,requested,"200"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        (out/(case+".log")).write_text(p.stdout)
        if p.returncode==0 or requested.exists() or "bd_clock_checks.tcl" not in p.stdout:
            raise ValueError("Stage accepted damaged source: "+case)
    print("PASS missing and corrupted BD checker rejected before staging")

if __name__=="__main__":
    main()
