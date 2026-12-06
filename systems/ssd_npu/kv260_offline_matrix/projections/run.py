"""Full-width per-row Gemma Q8 matvec replay through the dense RTL port."""
import hashlib
import argparse
import json
import re
import subprocess
from pathlib import Path

import numpy as np

from model_io import records, tensor_directory

HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[2]
GENERATED = HERE / "vectors"
GENERATED.mkdir(exist_ok=True)
MODEL = BUILD / "kv260-gemma-board/build/local/model.gguf"
MODEL_SHA = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
Q8 = np.dtype([("scale", "<f2"), ("lanes", "i1", (32,))])
BASE = 37

def sha(payload):
    return hashlib.sha256(payload).hexdigest()

def quantize(x):
    block = x.reshape(20, 32)
    scales = np.abs(block).max(axis=1)/np.float32(127)
    inverse = np.divide(np.float32(1), scales, where=scales!=0, out=np.zeros_like(scales))
    packed = np.zeros(20,dtype=Q8)
    packed["scale"] = scales
    packed["lanes"] = np.rint(block * inverse[:,None]).astype(np.int8)
    return packed

def fixed_oracle(w, x):
    # Each product contains a <=20-bit signed dot and two <=11-bit binary
    # significands. Therefore each individual scaled term is exact in binary64.
    dots = (w["lanes"].astype(np.int32) * x["lanes"]).sum(axis=2,dtype=np.int32)
    term = np.ldexp(dots.astype(np.float64)*w["scale"].astype(np.float64)*x["scale"].astype(np.float64),40)
    assert np.all(np.isfinite(term))
    assert np.all(np.abs(term).sum(axis=1,dtype=np.float64) < 2**62)
    return np.floor(term).astype(np.int64).sum(axis=1,dtype=np.int64)

def test(case, x, blocks, boundaries, stall=0):
    weights = np.concatenate(blocks,axis=0)
    rows = len(weights)
    expected = fixed_oracle(weights,x)
    payload = x.tobytes() + bytes(8) + weights.tobytes()
    payload += bytes(-len(payload)%16)
    mem = GENERATED / (case + ".hex")
    with mem.open("w") as f:
        for i in range(0,len(payload),16):
            f.write(payload[i:i+16][::-1].hex()+"\n")
    csv = GENERATED / (case + ".csv")
    cmd = ["vvp",str(HERE / "tb.vvp"),"+IN="+str(mem),"+OUT="+str(csv),
           f"+ROWS={rows}", f"+BASE={BASE}", f"+STALL={stall}"]
    log = subprocess.check_output(cmd,cwd=HERE,text=True,stderr=subprocess.STDOUT)
    (GENERATED / (case+".log")).write_text(log)
    stats = {k:int(v) for k,v in re.findall(r"(\w+)=(-?\d+)",log)}
    assert "PASS" in log and stats["rows"]==rows
    values = [tuple(map(int,row.split(","))) for row in csv.read_text().splitlines()]
    calc = np.array([v for _,v,_ in values],dtype=np.int64)
    assert np.array_equal(calc,expected), case
    assert [i for i,_,_ in values]==list(range(BASE,BASE+rows))
    data = {"case":case, "input_valid_stalls":bool(stall), **stats,
            "weight_bytes":weights.nbytes,"activation_payload_bytes":x.nbytes,
            "dense_output_payload_bytes":rows*8,"weight_sha256":sha(weights.tobytes()),
            "quantized_activation_sha256":sha(x.tobytes()),"fixed_mismatches":0, "groups":{}}
    start=0
    for name,y in boundaries:
        end = start+len(y)
        y64 = np.ldexp(calc[start:end].astype(np.float64),-40)
        delta=np.abs(y64-y.astype(np.float64))
        tol=1e-5+1e-5*np.abs(y.astype(np.float64))
        data["groups"][name]={
            "rows":len(y),"first_cycle":values[start][2],"last_cycle":values[end-1][2],
            "max_absolute_cpu_error":float(delta.max()),"rms_cpu_error":float(np.sqrt(np.mean(delta**2))),
            "float32_bit_equal":int((y.view(np.uint32)==y64.astype(np.float32).view(np.uint32)).sum()),
            "tolerance_failures":int((delta>tol).sum()),"cpu_output_sha256":sha(y.tobytes())}
        assert np.all(delta<=tol), data
        start=end
    print(case,stats,flush=True)
    return data

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--model",type=Path,default=MODEL)
    args=parser.parse_args()
    assert sha(args.model.read_bytes())==MODEL_SHA,"unexpected GGUF"
    tensors=tensor_directory(args.model)
    captures={name:(x[0],y[0]) for name,graph,x,y in records(HERE/"capture.bin") if graph==1 and len(x)==1 and len(y)==1}
    names={"q":"attn_q","k":"attn_k","v":"attn_v","gate":"ffn_gate","up":"ffn_up"}
    counts={"q":1024,"k":256,"v":256,"gate":2048,"up":2048}
    ops={}
    info={}
    for label,op in names.items():
        name=f"blk.0.{op}.weight"
        t=tensors[name]
        assert t["type"]==8 and t["dims"]==[640,counts[label]]
        x,y=captures[name]
        w=np.memmap(args.model,mode="r",offset=t["start"],dtype=Q8,shape=(counts[label],20))
        assert x.shape==(640,) and y.shape==(counts[label],)
        ops[label]=(x,y,w)
        info[label]={"name":name,**t,"matrix_sha256":sha(w.tobytes()),"activation_f32_sha256":sha(x.tobytes())}
    subprocess.run(["iverilog","-g2012","-s","projections_tb","-o","tb.vvp","projections_tb.sv","rtl/projections.v","rtl/kv_q8_block.v"],cwd=HERE,check=True)
    cases=[]
    for name,labels in [("ffn",["gate","up"]),("qkv",["q","k","v"])]:
        x=ops[labels[0]][0]
        for label in labels:
            assert np.array_equal(ops[label][0].view(np.uint32),x.view(np.uint32))
        cases.append(test(name,quantize(x),[ops[k][2] for k in labels],[(k,ops[k][1]) for k in labels]))
        for k in labels:
            cases.append(test(k,quantize(x),[ops[k][2]],[(k,ops[k][1])]))
    rng=np.random.default_rng(20261206)
    directed=np.zeros((7,20),dtype=Q8)
    directed["lanes"]=rng.integers(-128,128,size=(7,20,32),dtype=np.int16)
    directed["scale"]=rng.choice([2**-24,-2**-21,0,0.03,-0.17],size=(7,20))
    activation=np.zeros(20,dtype=Q8)
    cases.append(test("empty",activation,[directed[:0]],[]))
    cases.append(test("zero",activation,[directed[:1]],[],1))
    activation["lanes"]=rng.integers(-128,128,size=(20,32),dtype=np.int16)
    activation["scale"]=rng.choice([2**-24,2**-20,0.01,-0.02],size=20)
    cases.append(test("signed_stalled_odd",activation,[directed],[],1))
    report={"gguf_sha256":MODEL_SHA,"capture_sha256":sha((HERE/"capture.bin").read_bytes()),
            "prompt_and_greedy_tokens":json.loads((HERE/"capture.json").read_text()),
            "decode_graph_index":1,"layer_index":0,"cpu_capture":"native armv8-a fallback pinned llama.cpp",
            "shared_activation_bitwise_equal":{"ffn":True,"qkv":True},"tensors":info,"cases":cases}
    (HERE/"results.json").write_text(json.dumps(report,indent=2)+"\n")
if __name__=="__main__":
    main()
