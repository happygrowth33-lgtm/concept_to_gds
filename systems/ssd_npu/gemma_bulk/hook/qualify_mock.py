"""Check full ARM integration in software. Run with physical drivers absent."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

p = argparse.ArgumentParser()
p.add_argument("runtime", type=Path)
p.add_argument("model", type=Path)
p.add_argument("mock", type=Path)
p.add_argument("oracle", type=Path)
p.add_argument("holdout", type=Path)
args = p.parse_args()
rt = args.runtime.resolve()
mock = args.mock.resolve()
sha = lambda f: hashlib.sha256(f.read_bytes()).hexdigest()
expected = json.loads(args.oracle.read_text())["prompts"]
expected["holdout"] = json.loads(args.holdout.read_text())
rec = {"environment":"ARM64 Linux VM; software callback only","client_sha256":sha(rt/"client"),
       "cpu_library_sha256":sha(rt/"libggml-cpu.so"),"model_sha256":sha(args.model),"runs":[]}
for name, oracle in expected.items():
    cmd = [str(rt/"client"), str(args.model), "4", oracle["request"]["prompt"], "16"]
    env = {k:v for k,v in os.environ.items() if not k.startswith(("KHC_","GEMMA_")) and k!="LD_PRELOAD"}
    env.update(LD_LIBRARY_PATH=str(rt), GEMMA_SAMPLER="neon")
    for mode in ["control","qualification","timed"]:
        opts = {} if mode=="control" else dict(KHC_ENABLE="1", KHC_VERIFY="1" if mode=="qualification" else "0", LD_PRELOAD=str(mock))
        proc = subprocess.run(cmd,env=dict(env,**opts),capture_output=True,text=True,check=True,timeout=120)
        out=json.loads(proc.stdout)
        ref=oracle["response"]
        if (out["prompt_ids"][0]!=2 or out["prompt_ids"][1:]+out["output_ids"]!=ref["context"] or
            ref["response"].encode().hex()!=out["delivered_hex"] or out["eog"] or len(out["output_ids"])!=16):
            raise ValueError(f"{name} token mismatch")
        lines=[ln for ln in proc.stderr.splitlines() if ln.startswith("KHC1_HOOK")]
        phase={}
        if mode=="control" and lines: raise ValueError("unexpected mock work")
        if mode!="control":
            if len(lines)!=3: raise ValueError("incomplete phase accounting")
            for ln,(label,n) in zip(lines,[("warmup",1),("prefill",1),("decode",15)]):
                m = re.fullmatch(r"KHC1_HOOK phase=(\w+) tensor=(token_embd\.weight|output\.weight) K=640 N=262144 row=0 rows=(\d+) blocks=(\d+) verified_rows=(\d+) wall_ns=([1-9]\d*)",ln)
                if not m or m[1]!=label or list(map(int,m.groups()[2:5])) != [n,20*n,n if mode=="qualification" else 0]:
                    raise ValueError(ln)
                phase[label]=dict(rows=n,tensor=m[2],K=640,N=262144)
        rec["runs"].append(dict(prompt=name,mode=mode,exact_tokens=True,rows=phase))
    if name=="short":
        for fault,opts,reason in [
            ("corrupt_sum",dict(KHC_ENABLE="1",KHC_VERIFY="1",LD_PRELOAD=str(mock),KHC_MOCK_CORRUPT="1"),"integer partial mismatch"),
            ("missing_callback",dict(KHC_ENABLE="1"),"missing khc_dot_raw")]:
            proc=subprocess.run(cmd,env=dict(env,**opts),capture_output=True,text=True,timeout=10)
            if proc.returncode==0 or reason not in proc.stderr: raise ValueError(f"fault escaped: {fault}")
            rec["runs"].append(dict(fault=fault,rejected=True))
print(json.dumps(rec,indent=2))
