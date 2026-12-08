#!/usr/bin/env python3
"""Bounded N4H1 real DDR-responder replay using the clean source-only export."""
import argparse
import json
import os
import subprocess
from pathlib import Path
from bench import BASE,D,ROOT,digest,gitfile

PIN="09f14cbc10b8d11f0e07d93dc440d6ab402588ab"

def measure(out,tag,exe,head,hidden):
    items={}
    for pos,rate,stalls,plain in [(0,12,0,0),(0,6,0,0),(0,12,0,1),(0,6,1,0),
                                   (1,12,0,0),(1,6,0,0),(3,12,0,0),(3,6,0,0)]:
        key=f'{tag}-{pos}-{rate}-{stalls}-{plain}'
        proc=subprocess.run([exe,'real',str(plain),'200',str(rate),str(stalls),'-',head,hidden,str(pos)],
                            text=True,capture_output=True)
        (out/(key+'.log')).write_text(proc.stdout+proc.stderr)
        if proc.returncode:raise ValueError(key)
        items[key]=json.loads(proc.stdout)
        print(key,items[key]['cycles'],items[key]['survivors'],flush=True)
    return items

def compare(all_results):
    for k,val in all_results.items():
        if k.startswith('overlap-'):
            old=all_results['base-'+k.removeprefix('overlap-')]
            varying={'cycles','phase_cycles'}
            # The global cap stops parallel mask/gather controllers. Other ports may have
            # already issued another sparse row. Keep each measured byte count in the receipt.
            if k=='overlap-0-6-0-0':
                delta=[n-b for n,b in zip(val['R_bytes'],old['R_bytes'],strict=True)]
                if not (val['fallback'] and old['fallback'] and delta==[-688,-688,0,0]):
                    raise ValueError('Fallback read geometry changed')
                varying.add('R_bytes')
            if {n:v for n,v in old.items() if n not in varying} != {
                n:v for n,v in val.items() if n not in varying}:
                raise ValueError("N4 traffic or decision differs: "+k)

def run(args):
    os.setpriority(os.PRIO_PROCESS,0,20)
    out,export,head,hidden=(p.resolve() for p in vars(args).values());out.mkdir()
    if subprocess.check_output(["git","-C",export,"rev-parse","HEAD"],text=True).strip()!=PIN:
        raise ValueError("Required source-only N4 export "+PIN)
    if subprocess.check_output(["git","-C",export,"status","--porcelain","--untracked-files=no"]):
        raise ValueError("Modified N4 export")
    n4=export/"designs/gemma_head_two_pass"
    tb=(n4/"tb/gemma_head_two_pass_tb.cpp").read_text()
    for old,new in [('tick>=24','tick>=(192*mhz+999)/1000'),('first>=12','first>=(96*mhz+999)/1000')]:
        if tb.count(old)!=1:raise ValueError("Memory-time anchor")
        tb=tb.replace(old,new)
    cpp=out/"bench.cpp";cpp.write_text(tb)
    base=out/"base.sv";rel="designs/gemma_q8_exact/rtl/gemma_q8_exact.sv";base.write_bytes(gitfile(BASE,rel))
    hf=D/"gemma_q8_exact/rtl/hardfloat";items={}
    for tag,dot in [('base',base),('overlap',ROOT/rel)]:
        obj=out/(tag+'-obj')
        with (out/(tag+'.build.log')).open('w') as log:
            subprocess.run(["verilator","--cc","--exe","--build","-j","1","--Mdir",obj,"--top-module","gemma_head_two_pass",
                            "-GVOCAB_ROWS=4096","-GSURVIVOR_CAP=256","-O2","-Wno-fatal","-I"+str(hf),
                            "-CFLAGS","-std=c++17 -O2 -ffp-contract=off -DNROWS=4096 -DCAP=256 -I"+str(export/"designs/gemma_head_u_lane/tb"),
                            *sorted((n4/"rtl").glob("*.sv")),export/"designs/kv260_hp_head4/rtl/kv_hp_reader.v",dot,
                            *sorted(hf.glob('*.v')),cpp],stdout=log,stderr=subprocess.STDOUT,check=True)
        items.update(measure(out,tag,obj/'Vgemma_head_two_pass',head,hidden))
    compare(items)
    (out/'results.json').write_text(json.dumps(items,indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for s in ('out','export','head','hidden'):p.add_argument(s,type=Path)
    run(p.parse_args())
