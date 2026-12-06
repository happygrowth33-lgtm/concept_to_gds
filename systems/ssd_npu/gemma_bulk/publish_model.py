"""Publish verified physical KHC1/KHH1 pairs to the project's existing live monitor."""
import argparse
import hashlib
from head_ports import validate_ports, validate_staging
import json
from pathlib import Path
import re
import subprocess
import sys

here=Path(__file__).resolve().parent
p=argparse.ArgumentParser()
p.add_argument("model_dir",type=Path)
p.add_argument("campaign",type=Path)
p.add_argument("candidate")
p.add_argument("--loaded-bitstream",type=Path,required=True,help="the exact approved bit.bin file")
a=p.parse_args()
if not re.fullmatch("[0-9a-f]{40}",a.candidate): p.error("candidate must be a full commit SHA")
def read(path): return json.loads(path.read_text())
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
summary=json.loads(subprocess.check_output([sys.executable,str(here/"analyze_model.py"),str(a.model_dir)]))
if summary["firmware"]!=sha(a.loaded_bitstream): raise ValueError("firmware hash mismatch")
refs={k:v["response"] for k,v in read(here.parent/"gemma_board/evidence/ollama.json")["prompts"].items()}
refs["holdout"]=read(here.parent/"gemma_evolution/holdout.json")["response"]
rows=[json.loads(s) for s in (a.model_dir/"runs.jsonl").read_text().splitlines()]
q=read(a.model_dir/"qualification.json")
for r in [*rows,q]:
    oracle=refs[r["prompt"]]
    if (r["eog"] or r["prompt_ids"][0]!=2 or r["prompt_ids"][1:]+r["output_ids"]!=oracle["context"]
        or r["delivered_hex"]!=oracle["response"].encode().hex() or not 0<r["prefill_s"]<=r["ttft_s"]<r["elapsed_s"]):
        raise ValueError("trace mismatch")
    if r["arm"]=="pl":
        if summary["kind"] == "KHH2":
            validate_staging(r["staging"][0])
        for phase,n in [("warmup",1),("prefill",1),("decode",15)]:
            h,d=r["hook"][phase],r["dma"][phase]
            if summary["kind"]=="KHC1":
                if ((h["row"],h["K"],h["N"],h["rows"],h["verified_rows"],d["calls"],d["blocks"],d["bytes"])
                    !=(0,640,262144,n,n if r["verified_native"] else 0,n,20*n,1280*n)):
                    raise ValueError("KHC1 work mismatch")
            elif (h["calls"]!=n or h["certified"]+h["fallback"]!=n or h["errors"] or
                  h["checked"]!=(h["certified"] if r["verified_native"] else 0) or d["calls"]!=n or
                  d["bytes"]!=(178260672 if summary["kind"]=="KHH2" else 178259296)*n or d["rows"]!=262144*n): raise ValueError("KHH1 work mismatch")
            if summary["kind"] == "KHH2":
                validate_ports(d, n)
            if min(d["cycles"],d["ioctl_ns"])<=0: raise ValueError("missing hardware counters")
    elif r["dma"] or r["hook"]: raise ValueError("hardware-active CPU control")
out=a.campaign/"board-runs";out.mkdir(parents=True,exist_ok=True)
for rnd in range(1,4):
    group=[r for r in rows if r["round"]==rnd]
    pl=[r for r in group if r["arm"]=="pl"]
    tag=f"gemma-{a.candidate[:8]}-{summary['kind'].lower()}-r{rnd}"
    log=(json.dumps(dict(candidate=a.candidate,runs=group,qualification=q,summary=summary),indent=2)+"\n").encode()
    row=dict(board="KV260",model="Gemma 3 270M",boundary="prompt_to_final_delivery",exact_tokens_pass=True,
             execution="cpu+pl",candidate=a.candidate,output_tokens=sum(len(r["output_ids"]) for r in pl),
             elapsed_s=sum(r["elapsed_s"] for r in pl),measured_at=pl[-1]["finished_at"],
             contract_sha256=sha(here.parent/"gemma_board/contract.json"),evidence_sha256=hashlib.sha256(log).hexdigest(),
             bitstream_sha256=summary["firmware"])
    for suffix,data in [("log",log),("json",(json.dumps(row,indent=2)+"\n").encode())]:
        f=out/(tag+"."+suffix)
        tmp=f.with_suffix("."+suffix+".tmp")
        tmp.write_bytes(data);tmp.replace(f)
