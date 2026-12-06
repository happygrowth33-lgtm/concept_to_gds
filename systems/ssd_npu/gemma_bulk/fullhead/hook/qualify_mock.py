"""Full frozen model, genuine signed-Q40 arithmetic in a software callback."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
p=argparse.ArgumentParser()
for name in ["runtime","model","mock","oracle","holdout","output"]: p.add_argument(name,type=Path)
args=p.parse_args()
rt=args.runtime.resolve()
prompts=json.loads(args.oracle.read_text())["prompts"]
prompts["holdout"]=json.loads(args.holdout.read_text())
digest=lambda f: hashlib.sha256(f.read_bytes()).hexdigest()
env={k:v for k,v in os.environ.items() if not k.startswith(("KHH_","GEMMA_","LD_PRELOAD"))}
env.update(LD_LIBRARY_PATH=str(rt),GEMMA_SAMPLER="neon",GGML_NO_BACKTRACE="1")
evidence=dict(environment="ARM64 Linux VM, software emulated KHH1",runtime={name:digest(rt/name) for name in ["client","libggml-cpu.so","libllama.so"]},model_sha256=digest(args.model),runs=[])
assert evidence["model_sha256"]=="e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
def record(**fields):
    evidence["runs"].append(fields)
    args.output.write_text(json.dumps(evidence,indent=2)+"\n")
    print(fields.get("prompt","fault"),fields.get("mode",fields.get("fault","")),flush=True)
for name,v in prompts.items():
    cmd=[str(rt/"client"),str(args.model),"4",v["request"]["prompt"],"16"]
    for mode in ["control","qualified","certified","uncertain"]:
        settings=dict(env)
        if mode!="control":
            settings.update(LD_PRELOAD=str(args.mock.resolve()),KHH_ENABLE="1",KHH_VERIFY=str(int(mode=="qualified")))
        if mode=="uncertain": settings["KHH_MOCK_FAULT"]="ambiguous"
        proc=subprocess.run(cmd,capture_output=True,text=True,env=settings,timeout=320)
        if proc.returncode!=0: raise ValueError(proc.stderr[-1200:])
        result=json.loads(proc.stdout); oracle=v["response"]
        if (oracle["context"]!=result["prompt_ids"][1:]+result["output_ids"] or result["prompt_ids"][0]!=2
                or result["delivered_hex"]!=oracle["response"].encode().hex() or len(result["output_ids"])!=16
                or result["eog"]): raise ValueError("output mismatch")
        counts={}
        for line in proc.stderr.splitlines():
            if not line.startswith("KHH_HOOK "): continue
            d=dict(kv.split("=") for kv in line.split()[1:])
            ph=d.pop("phase")
            counts[ph]={k:int(x) for k,x in d.items()}
        if mode=="control":
            if counts: raise ValueError("unexpected control offload")
        else:
            for ph,n in [("warmup",1),("prefill",1),("decode",15)]:
                c=counts[ph]
                if c["calls"]!=n or c["errors"] or c["fallback"]+c["certified"]!=n: raise ValueError(c)
                if mode=="uncertain" and c["fallback"]!=n: raise ValueError("unsafe acceptance")
                if mode=="qualified" and c["checked"]!=c["certified"]: raise ValueError("native check missing")
                if mode!="qualified" and c["checked"]: raise ValueError("unexpected native recomputation")
        record(prompt=name,mode=mode,exact_tokens_and_bytes=True,output_ids=result["output_ids"],counts=counts)
    if name=="short":
        for err,marker in [("false_cert","KHH_MISMATCH"),("transport","model forward failed")]:
            proc=subprocess.run(cmd,capture_output=True,text=True,env=dict(env,KHH_ENABLE="1",KHH_VERIFY="1",LD_PRELOAD=str(args.mock.resolve()),KHH_MOCK_FAULT=err),timeout=60)
            if proc.returncode==0 or marker not in proc.stderr: raise ValueError(err+proc.stderr[-1200:])
            record(fault=err,rejected=True)
