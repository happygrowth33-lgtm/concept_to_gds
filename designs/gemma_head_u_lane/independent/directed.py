#!/usr/bin/env python3
"""Small synthetic real-RTL checks. Each input consists of two equal 20-block rows."""
import argparse
import json
import os
import struct
import subprocess
from pathlib import Path

from proof import HERE, Q8, require


def f32(x):
    return struct.unpack("<f",struct.pack("<f",x))[0]


def half(h):
    return struct.unpack("<e",h.to_bytes(2,"little"))[0]


def bits(x):
    return int.from_bytes(struct.pack("<f",x),"little") if x else 0


def uniform(w,x,scale):
    # Each lane contains eight copies of one signed product. Each parity contributes 10 times.
    term=f32(8*w*x*scale);a=0
    for _ in range(10):a=f32(a+term)
    for _ in range(3):a=f32(a+a)
    return bits(a)


def vectors(path):
    cases=[("max_pair",0x7bff,0x7bff,-128,-128,0),
           ("min_pair",0x7bff,0x7bff,127,-128,0),
           ("negative_activation",0x7bff,0xfbff,-128,-128,0),
           ("negative_weight",0xfbff,0x7bff,-128,127,0),
           ("two_negative_scales",0xfbff,0xfbff,-128,-128,0),
           ("min_subnormal_both",1,1,-128,-128,0),
           ("negative_subnormal",0x8001,1,-128,-128,0),
           ("minus_zero",0x8000,0x7bff,127,-128,0),
           ("plus_zero",0,0xfbff,-128,127,0),
           ("zero_activation_code",0xfbff,0x7bff,-128,0,0),
           ("zero_times_infinity",0x7c00,0,-128,-128,0),
           ("nan_activation",0,0xfe01,0,0,0),
           ("last_beat_error",0x3c00,0x3c00,-128,-128,1)]
    vals=[]
    for name,sw,sx,w,x,transport in cases:
        bad=((sw>>10)&31)==31 or ((sx>>10)&31)==31
        fw=uw=0
        if not bad:
            scale=half(sw)*half(sx)
            low=16*(w//16)
            u=max(range(low,low+16),key=lambda a:a*x*scale)
            fw,uw=uniform(w,x,scale),uniform(u,x,scale)
        vals.append((name,sw,sx,w&255,x&255,fw,uw,bad,transport))
    path.write_text("".join(row[0]+" "+" ".join(f"{v:x}" for v in row[1:])+"\n" for row in vals))
    return vals


def test(build):
    build.mkdir()
    os.setpriority(os.PRIO_PROCESS,0,20)
    hf=Q8.parent/"hardfloat"
    t=HERE.parent
    d=t.parent
    vals=vectors(build/"vectors.txt")
    variants=[("plain",None),("upper",None),("narrow_half",("[17:0] half2","[16:0] half2")),
              ("narrow_lane",("[18:0] lane3","[17:0] lane3"))]
    receipts={}
    for name,mutation in variants:
        obj=build/name
        q8=Q8
        if mutation:
            q8=build/(name+".sv")
            old,new=mutation;text=Q8.read_text()
            require(text.count(old)==1,"Missing narrowing anchor")
            q8.write_text(text.replace(old,new))
        plain=name=="plain"
        top="gemma_head_lane" if plain else "gemma_head_u_lane"
        rtl=[d/"gemma_resident_head/rtl/gemma_head_lane.sv",d/"gemma_fused_ffn/rtl/pfl_fused_input.v"] if plain else sorted((t/"rtl").glob("*"))
        flags="-O2 -ffp-contract=off -std=c++17"+(" -DPLAIN" if plain else "")
        with (build/(name+".build.log")).open("w") as log:
            subprocess.run(["verilator","--cc","--exe","--build","-j","1","-O2","-Wno-fatal",
                            "-I"+str(hf),"-CFLAGS",flags,"--top-module",top,"--Mdir",obj,
                            *rtl,q8,*sorted(hf.glob("*.v")),HERE/"finite_tb.cpp"],check=True,stdout=log,stderr=subprocess.STDOUT)
        p=subprocess.run([obj/("V"+top),build/"vectors.txt"],capture_output=True,text=True)
        msg=p.stdout+p.stderr
        (build/(name+".log")).write_text(msg)
        if mutation:
            require(p.returncode==1 and "FAIL " in msg,name+" mutant survived")
            receipts[name]=msg.split("FAIL ",1)[1].strip()
        else:
            require(p.returncode==0 and msg.count("PASS ")==len(vals),msg)
            receipts[name]={"rows":2*len(vals),"scenarios":len(vals)}
    result={"expected_cases":[{"case":v[0],"exact_bits":f"{v[5]:08x}","upper_bits":f"{v[6]:08x}",
                               "numeric_fault":bool(v[7]),"inject_last_response_error":bool(v[8])} for v in vals],
            "real_rtl":receipts}
    (build/"directed.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(receipts,indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("build",type=Path)
    test(p.parse_args().build.resolve())
