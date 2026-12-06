"""Compare baseline/candidate on the same archived CPU capture, GGUF and Verilator bench."""
import argparse
import concurrent.futures
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE=Path(__file__).resolve().parent
DEFAULT_PROJ=HERE.parent.parent/"offline-matrix/projections"
if not DEFAULT_PROJ.is_dir():
    DEFAULT_PROJ=HERE.parents[1]/"projections"

def compile_top(item):
    name,rtl,n,proj,temp=item
    out=temp/f"{name}-n{n}"
    cmd=["verilator","--binary","--timing","-Wno-fatal","--top-module","parallel_tb",f"-GLANES={n}",
         "--Mdir",str(out),str(proj/"parallel_tb.sv"),*[str(p) for p in sorted(rtl.glob("*.v"))]]
    with (temp/f"compile-{name}-{n}.log").open("w") as stream:
        subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT,check=True)
    return out/"Vparallel_tb"

def simulate(item):
    exe,name,n,stall,group,x,w,expected,temp=item
    path=temp/f"{name}-{group}-{n}-{stall}"
    path.mkdir(exist_ok=True)
    base=path/"stream"
    shard=len(w)//n
    for i,rows in enumerate(np.split(w,n)):
        stream=x+bytes(8)+rows.tobytes()
        stream+=bytes(-len(stream)%16)
        file=Path(f"{base}.{i}.hex")
        with file.open("w") as f:
            f.writelines(stream[j:j+16][::-1].hex()+"\n" for j in range(0,len(stream),16))
    cmd=[str(exe),f"+SHARD={shard}",f"+STALL={stall}",f"+PREFIX={base}"]
    out=subprocess.check_output(cmd,text=True,stderr=subprocess.STDOUT)
    (path/"sim.log").write_text(out)
    match=re.search(r"PASS lanes=(\d+) cycles=(\d+) peak_concurrent_results=(\d+)",out)
    assert match and int(match[1])==n
    ports=[]
    out_rows=[]
    for i in range(n):
        csv=Path(f"{base}.{i}.csv")
        got=np.loadtxt(csv,delimiter=",",dtype=np.int64,ndmin=2)
        assert np.array_equal(got[:,0],37+np.arange(shard*i,shard*(i+1)))
        assert np.array_equal(got[:,1],expected[i*shard:(i+1)*shard])
        m=re.search(rf"lane={i} rows=(\d+) beats=(\d+) first=(\d+) last=(\d+)",out)
        assert m and int(m[1])==shard and int(m[2])==43+(shard*680+15)//16
        assert int(m[3])==int(got[0,2]) and int(m[4])==int(got[-1,2])
        out_rows.append(got)
        ports.append({"beats":int(m[2]),"first_cycle":int(m[3]),"last_cycle":int(m[4])})
    triple=np.concatenate(out_rows)
    return {"implementation":name,"group":group,"engines":n,"seeded_stall":bool(stall),
            "rows":len(w),"cycles":int(match[2]),"peak_concurrent":int(match[3]),
            "input_bytes":sum(16*p["beats"] for p in ports),"result_bytes":8*len(w),
            "rows_indices_cycles_sha256":hashlib.sha256(triple.astype("<i8").tobytes()).hexdigest(),
            "values_sha256":hashlib.sha256(triple[:,1].astype("<i8").tobytes()).hexdigest(),
            "ports":ports}

def quantize(values,dtype):
    blocks=values.reshape(-1,32)
    scales=np.max(np.abs(blocks),axis=1)/np.float32(127)
    inv=np.divide(np.float32(1),scales,where=scales!=0,out=np.zeros_like(scales))
    packed=np.empty(len(scales),dtype=dtype)
    packed["scale"]=scales
    packed["lanes"]=np.rint(blocks*inv[:,None]).astype(np.int8)
    return packed

def fixed_oracle(weight,activation):
    # Finite binary16 scales are exact integers in units of 2^-24.
    w=np.ldexp(weight["scale"].astype(np.float64),24).astype(np.int64).astype(object)
    a=np.ldexp(activation["scale"].astype(np.float64),24).astype(np.int64).astype(object)
    dot=(weight["lanes"].astype(np.int32)*activation["lanes"]).sum(axis=2,dtype=np.int32)
    # Floor to Q40 independently using arbitrary-precision signed integers.
    rows=((dot.astype(object)*w*a)//256).sum(axis=1)
    assert all(-(1<<63)<=s<(1<<63) for s in rows)
    return rows.astype(np.int64)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--original",type=Path,default=DEFAULT_PROJ)
    parser.add_argument("--model",type=Path,required=True)
    parser.add_argument("--candidate",type=Path,default=HERE/"rtl")
    parser.add_argument("--output",type=Path,default=HERE/"verify")
    args=parser.parse_args()
    proj=args.original.resolve()
    art=args.output.resolve()
    art.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(proj))
    from model_io import records, tensor_directory
    q8=np.dtype([("scale","<f2"),("lanes","i1",(32,))])
    assert hashlib.sha256(args.model.read_bytes()).hexdigest()=="e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
    captures={name:x[0] for name,graph,x,y in records(proj/"capture.bin") if graph==1}
    tensors=tensor_directory(args.model)
    groups=[]
    for group,tags in (("ffn",["ffn_gate","ffn_up"]),("qkv",["attn_q","attn_k","attn_v"])):
        keys=[f"blk.0.{tag}.weight" for tag in tags]
        x=quantize(captures[keys[0]],q8)
        w=[]
        for key in keys:
            assert np.array_equal(captures[keys[0]],captures[key])
            w.append(np.memmap(args.model,mode="r",offset=tensors[key]["start"],dtype=q8,shape=(tensors[key]["dims"][1],20)))
        w=np.concatenate(w)
        groups.append((group,x.tobytes(),w,fixed_oracle(w,x)))
    impl=(("baseline",proj/"rtl"),("candidate",args.candidate.resolve()))
    compiles=[(name,rtl,n,proj,art) for name,rtl in impl for n in (1,2,4)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        binaries=list(pool.map(compile_top,compiles))
        jobs=[(exe,name,n,stall,group,x,w,expected,art) for exe,(name,rtl,n,_,_) in zip(binaries,compiles)
              for group,x,w,expected in groups for stall in (0,1)]
        rows=list(pool.map(simulate,jobs))
    banks=[r for r in rows if r["implementation"]=="candidate"]
    for r in banks:
        a=next(q for q in rows if q["implementation"]=="baseline" and
               all(r[k]==q[k] for k in ("group","engines","seeded_stall")))
        r["cycle_delta"]=r["cycles"]-a["cycles"]
        r["byte_delta"]=r["input_bytes"]-a["input_bytes"]
        assert a["values_sha256"]==r["values_sha256"]
        r["all_row_cycles_and_ids_equal"]=(r["rows_indices_cycles_sha256"]==a["rows_indices_cycles_sha256"])
        print(r["group"],r["engines"],r["seeded_stall"],r["cycles"],r["cycle_delta"],r["byte_delta"],r["all_row_cycles_and_ids_equal"])
    (art/"compare.json").write_text(json.dumps(rows,indent=2)+"\n")
if __name__=="__main__":
    main()
