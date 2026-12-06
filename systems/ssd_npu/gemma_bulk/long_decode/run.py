"""Separate EOS and extended continuation acceptance following primary measured trials."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument("--kind", choices=("KHH1", "KHH2"), required=True)
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--cpu-only", action="store_true")
args = parser.parse_args()
here = Path(__file__).resolve().parent
root = here.parent
model = root.parent/"model.gguf"
cpu = root.parent/"evolution-v1/a53"
if hashlib.sha256(model.read_bytes()).hexdigest() != "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881":
    raise ValueError("wrong auxiliary GGUF")
sequence = [("empty", "cpu"), ("continuation", "cpu")]
if not args.cpu_only:
    sequence = [("empty","cpu"),("empty","pl"),("continuation","cpu"),("continuation","pl"),
                ("continuation","pl"),("continuation","cpu")]
with args.out.open("x") as out:
    for case, arm in sequence:
        prefix = "" if case == "empty" else "continuation-"
        request = json.loads((here/(prefix+"request.json")).read_text())
        oracle = json.loads((here/(prefix+"ollama.json")).read_text())
        env = {k:v for k,v in os.environ.items() if not k.startswith(("KHH", "KHC", "KV260_DOT", "GEMMA_", "LD_PRELOAD"))}
        rt = cpu if arm=="cpu" else root/args.kind.lower()
        env.update(LD_LIBRARY_PATH=str(rt), GEMMA_SAMPLER="neon", GEMMA_BATCH_THREADS="4",
                   GEMMA_FLASH="auto", GEMMA_UBATCH="128")
        if arm=="pl":
            plugin = "libkhh2_user.so" if args.kind=="KHH2" else "libkhh_user.so"
            env.update(LD_PRELOAD=str(root/plugin),KHH_ENABLE="1",KHH_VERIFY="0")
        proc = subprocess.run([str(rt/"client"),str(model),"4",request["prompt"],"64"],
                              capture_output=True,text=True,env=env,timeout=120,check=True)
        row = json.loads(proc.stdout)
        out_ids = row["output_ids"]
        if (row["prompt_ids"][1:]+out_ids != oracle["context"] or
            row["delivered_hex"] != oracle["response"].encode().hex() or
            row["eog"] != (oracle["done_reason"]=="stop")):
            raise ValueError("external token/byte/EOS mismatch for "+case+" "+arm)
        head = {}
        for line in proc.stderr.splitlines():
            if line.startswith("KHH_HOOK "):
                vals=dict(x.split("=",1) for x in line.split()[1:])
                head[vals.pop("phase")] = {k:int(v) for k,v in vals.items()}
        if arm=="pl":
            expected = len(out_ids) if row["eog"] else len(out_ids)-1
            for phase, count in (("warmup",1),("prefill",1),("decode",expected)):
                entry=head.get(phase,{})
                if (entry.get("calls",0) != count or entry.get("errors",0) != 0
                        or entry.get("certified",0)+entry.get("fallback",0) != count):
                    raise ValueError("PL participation mismatch "+phase)
        elif head:
            raise ValueError("unexpected accelerator on CPU control")
        row.update(arm=arm,case=case,qualifies=True,head=head,
                   e2e_tps=len(out_ids)/row["elapsed_s"] if out_ids else None,
                   decode_tps=(len(out_ids)-1)/(row["elapsed_s"]-row["ttft_s"]) if len(out_ids)>1 else None)
        out.write(json.dumps(row,separators=(",",":"))+"\n")
        out.flush()
