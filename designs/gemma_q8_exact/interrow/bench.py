#!/usr/bin/env python3
"""Run native production lane, captured activation, and direct-interface row stress tests."""
import argparse
import hashlib
import os
import subprocess
import json
from pathlib import Path
from cases import generate
HERE=Path(__file__).resolve().parent
D=HERE.parents[1]
ROOT=D.parent
BASE="692b0fa99a6774530a119c5d3be207e87f4090b2"
UPPER="cea11ddf553aebe931968ab2af01b6250739774d"
def gitfile(rev,path):return subprocess.check_output(["git","-C",ROOT,"show",f"{rev}:{path}"])
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,"sha256").hexdigest()

def measured_specialization(src):
    branch=src[src.index('    if (ROW_OVERLAP) begin'):src.index('    assign out_valid')]
    active=branch.split('    end else begin')[0].splitlines()[1].removeprefix('    ')+'\n'
    specialized=src.replace('module gemma_q8_exact #(parameter ROW_OVERLAP=1)', 'module gemma_q8_exact').replace(branch,active)
    if hashlib.sha256(specialized.encode()).hexdigest()!='19fa121412ffd26bd927ebd449f6a8b9d3adc765421f19e4a0484c9ff3746a69':
        raise ValueError("Default specialization differs from the measured area and integration source")
    return specialized

def check_fixture_pins(fixtures):
    for name,expected in json.loads((HERE/'fixture-inputs.json').read_text()).items():
        if digest(fixtures/name)!=expected:raise ValueError('Body fixture changed: '+name)

def build(out,name,q8,upper):
    obj=out/(name+"-obj")
    hf=D/'gemma_q8_exact/rtl/hardfloat'
    with (out/(name+'.build.log')).open('w') as log:
        subprocess.run(['verilator','--cc','--exe','--build','-j','1','-O2','-Wno-fatal','--top-module','stream_top',
                        '-CFLAGS','-std=c++17 -O2 -ffp-contract=off','--Mdir',obj,'-I'+str(hf),HERE/'stream_top.sv',
                        D/'gemma_resident_head/rtl/gemma_head_lane.sv',D/'gemma_fused_ffn/rtl/pfl_fused_input.v',
                        *sorted(upper.glob('*')),q8,*sorted(hf.glob('*.v')),HERE/'stream.cpp'],check=True,stdout=log,stderr=subprocess.STDOUT)
    return obj/'Vstream_top'

def run(args):
    os.setpriority(os.PRIO_PROCESS,0,20)
    out=args.out.resolve();out.mkdir()
    private=[args.head,args.hidden,args.proj]
    pins=['f04e39f80b7a3c7a79a1d49782d7d271a0a625758f6d18693fa742fa6906701b','ab5cb0bfe59ac4f03b83f840fca555b72ba682a1fcbddedd78ea207c86243c6f','f32668d690a946517d499483e16e8ce6fab60181ab737def5b4a87342bdc09d1']
    if [digest(p) for p in private]!=pins:raise ValueError('Native file pins')
    check_fixture_pins(args.fixtures)
    generate(out/'cases',*private,args.fixtures)
    upper=out/'upper';upper.mkdir()
    for f in ('gemma_head_u_lane.sv','gemma_nibble_input.v'):
        (upper/f).write_bytes(gitfile(UPPER,'designs/gemma_head_u_lane/rtl/'+f))
    rel=Path('designs/gemma_q8_exact/rtl/gemma_q8_exact.sv')
    orig=out/'base.sv';orig.write_bytes(gitfile(BASE,rel))
    for name,src in [('base',orig),('overlap',ROOT/rel)]:
        exe=build(out,name,src,upper)
        with (out/(name+'.log')).open('w') as log:
            subprocess.run([exe,out/'cases'],stdout=log,stderr=subprocess.STDOUT,check=True)
        print(name,(out/(name+'.log')).read_text().splitlines()[-1],flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('out','head','hidden','proj','fixtures'):parser.add_argument(name,type=Path)
    run(parser.parse_args())
