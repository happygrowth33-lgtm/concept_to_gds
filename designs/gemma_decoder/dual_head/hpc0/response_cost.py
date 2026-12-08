#!/usr/bin/env python3
"""Replay fixed HP0 tensor traffic with independent direct-port response delays."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess

BENCH="a0c9e41e916898cabf9af629f5a7ec21b17890eb0ee5baa54347e3e173d0a65d"
HERE=Path(__file__).resolve().parent
DESIGNS=HERE.parents[2]
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def records(path):
    with path.open() as f:
        return list(csv.DictReader(f))
def run(bench, inputs, out):
    if sha(bench)!=BENCH:
        raise ValueError("unexpected R41 bench")
    out.mkdir()
    body=bench.read_text()
    for old,new in {
        'module bench;':'module bench;\n    integer read_extra,write_extra;',
        'if(!$value$plusargs("dual=%d",dual)': 'if(!$value$plusargs("read_extra_ps=%d",read_extra) || !$value$plusargs("write_extra_ps=%d",write_extra) || read_extra<0 || write_extra<0) $fatal;\n        if(!$value$plusargs("dual=%d",dual)',
        'r_due=$time+192000;':'r_due=$time+192000+read_extra;',
        'b_due=external_req+96000;':'b_due=external_req+96000+write_extra;',
    }.items():
        if body.count(old)!=1: raise ValueError(old)
        body=body.replace(old,new)
    source=out/"bench.sv"; source.write_text(body)
    rtl=[DESIGNS/"gemma_tensor_move/rtl/gemma_tensor_axi.sv",HERE.parent/"gemma_hp_lane_cdc.sv",HERE.parent/"gemma_clock_fifo.sv"]
    exe=out/"bench.vvp"
    subprocess.run(["iverilog","-g2012","-s","bench","-o",exe,source,*rtl],check=True)
    result=dict(time_unit="ns",scope="one command from each of nine local opcodes, position six, synthetic memory responder",
                base_first_read_ns=192,base_write_response_ns=96,
                pins={p.name:sha(p) for p in (bench,inputs/"demands.txt",inputs/"read.hex",*rtl)},runs=[])
    control=None; reference=None
    cases=[(0,0,0,0),(1,731,0,0),(1,1,0,0),(1,2499,0,0),(1,0,0,0),(1,-1,0,0),
           (0,0,40,40),(0,0,48,48),(0,0,56,56),(0,0,48,0),(0,0,0,48)]
    for dual,phase,r,w in cases:
        dest=out/f"case-{dual}-{phase}-{r}-{w}"; dest.mkdir()
        for name in ("demands.txt","read.hex"): (dest/name).symlink_to((inputs/name).resolve())
        log=subprocess.check_output(["vvp",exe,f"+dual={dual}",f"+phase={phase}",
            f"+read_extra_ps={r*1000}",f"+write_extra_ps={w*1000}"],cwd=dest,text=True)
        (dest/"simulation.log").write_text(log)
        if "PASS 3158 demands 2064 R beats" not in log: raise ValueError(log)
        data=records(dest/"events.csv")
        signature=[(row["seq"],row["pc"],row["op"],row["kind"],row["addr"]) for row in data]
        bus=sha(dest/"bus.csv")
        if control is None: control=data; reference=(signature,bus)
        if (signature,bus)!=reference: raise ValueError("demand or complete AXI bus payload changed")
        groups={}
        for a,b in zip(control,data):
            delta=(int(b["reply_ps"])-int(b["demand_ps"])-int(a["reply_ps"])+int(a["demand_ps"]))/1000
            groups.setdefault(b["kind"],[]).append(delta)
        result["runs"].append(dict(path="HP0 FIFO" if dual else "direct",head_first_offset_ps=phase,
            read_extra_ns=r,write_extra_ns=w,per_type={k:dict(count=len(v),sum_ns=sum(v),mean_ns=sum(v)/len(v)) for k,v in groups.items()},
            total_extra_ns=sum(sum(v) for v in groups.values()),events_sha256=sha(dest/"events.csv")))
    result["bus_payload_sha256"]=reference[1]
    return result
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ("bench","inputs","out"):ap.add_argument(arg,type=Path)
    args=ap.parse_args()
    print(json.dumps(run(args.bench,args.inputs,args.out.resolve()),indent=2))
