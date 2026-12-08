#!/usr/bin/env python3
"""Sequential low-priority bounded head sensitivity. All input tensors stay local."""
import argparse
import hashlib
import json
import mmap
import os
import struct
import subprocess
import time
from pathlib import Path

TB=Path(__file__).resolve().parent
CLOCKS={"single":(8000,0),"dual166":(6000,1177),"dual200":(5000,731)}
PORT_FIELDS="ar r aw w b ar_backpressure r_backpressure aw_backpressure w_backpressure b_backpressure r_budget w_budget r_latency b_latency max_read_bursts first_r_min_ps first_r_max_ps first_r_sum_ps b_min_ps b_max_ps b_sum_ps".split()

def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def compiled(out,mode,rows):
    binary=out/f"{mode}{rows}"/"obj/Vhead_cut_test"
    if not binary.is_file():
        subprocess.run(["bash",TB/"build.sh",binary.parents[1],mode,str(rows)],check=True,
                       env={**os.environ,"RTL_BUILD_JOBS":"1"})
    return binary

def argmax(head,rows):
    # Exactly one nonzero activation code; all other integer block dots are zero.
    # fp16 scale times a signed int8 is exactly representable in float32.
    with head.open("rb") as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as data:
        def score(row):
            scale,code=struct.unpack_from("<eb",data,row*680)
            return scale*code
        return max(range(rows),key=score)


def run(args):
    os.setpriority(os.PRIO_PROCESS,0,20)
    out=args.build.resolve();out.mkdir(exist_ok=True)
    head=args.head.resolve();proj=args.projections.resolve();fixtures=args.fixtures.resolve()
    saved=json.loads((TB/"fixture-sha256.json").read_text())
    assert digest(proj)==saved["arena_sha256"]
    for name,h in saved["fixtures_sha256"].items():assert digest(fixtures/name)==h
    input_hash=digest(head)
    assert input_hash=="f04e39f80b7a3c7a79a1d49782d7d271a0a625758f6d18693fa742fa6906701b"
    jobs=[]
    if args.profile=="bounded":
        for clock in CLOCKS:
            for rate in (12,9,6,0):jobs.append((4096,clock,rate,"matrix"))
    elif args.profile=="full":
        for rate in args.rates:
            for clock in ("single","dual166","dual200"):jobs.append((262144,clock,rate,"lm"))
    else:
        jobs=[(args.rows,args.clock,args.rates[0],args.scope)]
    results=[];tokens={}
    for rows,clock,rate,scope in jobs:
        period,phase=CLOCKS[clock];mode="single" if clock=="single" else "dual"
        if rows not in tokens:tokens[rows]=argmax(head,rows)
        exe=compiled(out,mode,rows)
        name=f"{clock}-{rows}-{rate}-{scope}"
        log=out/(name+".log");witness=out/(name+".bin")
        rec=out/(name+".json")
        if rec.exists():
            prev=json.loads(rec.read_text())
            if prev["binary_sha256"]==digest(exe) and prev["witness_sha256"]==digest(witness):
                results.append(prev);continue
            raise ValueError("Existing mismatched result: "+name)
        cmd=[exe,proj,fixtures,str(period),str(phase),witness,str(rate),head,str(rows),str(tokens[rows]),scope]
        start=time.perf_counter()
        with log.open("w") as f:subprocess.run(cmd,cwd=exe.parents[1],check=True,stdout=f,stderr=subprocess.STDOUT)
        wall=time.perf_counter()-start;lines=log.read_text().splitlines()
        if lines[-1]!="PASS":raise ValueError(name)
        ops={}
        for line in lines:
            v=line.split(",")
            if v[0]=="ABS":
                _,label,fault,ps,h,s=v
                assert int(fault)==0
                ops[label]={"elapsed_ps":int(ps),"head_cycles":int(h),"system_cycles":int(s),"ports":[]}
            elif v[0]=="PORT":
                _,label,port,*counts=v
                assert len(counts)==len(PORT_FIELDS)
                ops[label]["ports"].append({"p":int(port),**dict(zip(PORT_FIELDS,map(int,counts)))})
        result={"clock":clock,"period_ps":period,"phase_ps":phase,"rate_GBps":rate,"scope":scope,"rows":rows,
                "onehot_expected_token":tokens[rows],"head_sha256":input_hash,"elapsed_host_seconds":round(wall,3),
                "binary_sha256":digest(exe),"witness_sha256":digest(witness),"ops":ops}
        rec.write_text(json.dumps(result,indent=2)+"\n")
        print(name,[(k,v["elapsed_ps"]) for k,v in ops.items()],f"{wall:.1f}s",flush=True)
        results.append(result)
    groups={}
    for r in results:
        k=(r["rows"],r["scope"]);groups.setdefault(k,set()).add(r["witness_sha256"])
    assert all(len(h)==1 for h in groups.values()),groups
    return results

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("build",type=Path);ap.add_argument("projections",type=Path);ap.add_argument("fixtures",type=Path);ap.add_argument("head",type=Path)
    ap.add_argument("--profile",choices=["bounded","full","one"],default="bounded")
    ap.add_argument("--rows",type=int,default=4096);ap.add_argument("--clock",choices=CLOCKS,default="single")
    ap.add_argument("--rates",nargs="+",type=int,default=[12]);ap.add_argument("--scope",choices=["matrix","lm","body"],default="matrix")
    run(ap.parse_args())
