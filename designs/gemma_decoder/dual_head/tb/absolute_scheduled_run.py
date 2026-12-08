#!/usr/bin/env python3
"""Verify three back-to-back head operations driven by the real decoder RTL."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from absolute_sweep import CLOCKS, TB, argmax, digest

def verify(args):
    os.setpriority(os.PRIO_PROCESS,0,20)
    out,proj,fixture,head=map(Path.resolve,(args.build,args.projections,args.fixtures,args.head))
    out.mkdir()
    rows=4096
    token=argmax(head,rows)
    cases=[]
    for clock,(period,phase) in CLOCKS.items():
        mode="single" if clock=="single" else "dual"
        exe=out/mode/"obj/Vhead_cut_test"
        if not exe.exists():
            subprocess.run(["bash",TB/"build.sh",exe.parents[1],mode,str(rows),fixture],check=True,
                           env={**os.environ,"RTL_BUILD_JOBS":"1"})
        for rate in (12,6):
            log=out/f"{clock}-{rate}.log"
            with log.open("w") as f:
                subprocess.run([exe,proj,fixture,str(period),str(phase),os.devnull,str(rate),head,str(rows),str(token),"matrix"],
                               cwd=exe.parents[1],stdout=f,stderr=subprocess.STDOUT,check=True)
            lines=log.read_text().splitlines()
            if not lines or lines[-1]!="PASS":raise ValueError(log)
            events=[list(map(int,ln.split(",")[1:])) for ln in lines if ln.startswith("SCHED,")]
            if [e[:2] for e in events]!=[[16,1],[17,2],[14,3]]:raise ValueError(events)
            cases.append({"clock":clock,"rate_GBps":rate,"retired":4,"stale":0,"token":token,
                          "events":[dict(zip(["op","pc","accept_to_retire_handshake_ps","read_beats","write_bytes"],v)) for v in events]})
            print(clock,rate,events,flush=True)
    (out/"results.json").write_text(json.dumps(cases,indent=2)+"\n")

if __name__=="__main__":
    a=argparse.ArgumentParser(description=__doc__)
    for key in ["build","projections","fixtures","head"]:a.add_argument(key,type=Path)
    verify(a.parse_args())
