#!/usr/bin/env python3
"""Run one paired trial and enforce the locked KV260 contract."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys

here = Path(__file__).resolve().parent
base = here.parent / "gemma_board"
p = argparse.ArgumentParser()
p.add_argument("--campaign", type=Path, required=True)
p.add_argument("--generation", type=int, required=True)
p.add_argument("--parent-config", type=Path, required=True)
p.add_argument("--candidate-config", type=Path, required=True)
p.add_argument("--out", type=Path, required=True)
args = p.parse_args()
args.out.mkdir(exist_ok=True, parents=True)
load = lambda path: json.loads(path.read_text())
model_eval = load(base / "evidence/ollama.json")["prompts"]
held = load(here/"holdout.json")
oracle = {k:d["response"] for k,d in model_eval.items()}
oracle["holdout"] = held["response"]
prompts = dict(load(base/"prompts.json"), holdout=held["request"]["prompt"])
configs = {"parent": load(args.parent_config),"candidate": load(args.candidate_config)}
request = dict(arms=configs, generation=args.generation, prompts=prompts)

def save(path, obj):
    tmp = path.with_name(path.name+".tmp")
    tmp.write_text(json.dumps(obj, indent=2)+"\n")
    tmp.replace(path)

output = args.out/"board.json"
if not output.exists():
    ssh = json.loads(os.environ["KV260_SSH_ARGV"])
    proc = subprocess.run([*ssh, "python3 gemma-kv260/evolution-v1/board.py"],
                          input=json.dumps(request), capture_output=True, text=True, timeout=480)
    if proc.returncode:
        sys.exit("board transport/executor failed: "+proc.stderr[-1000:])
    save(output, dict(request_sha256=hashlib.sha256(json.dumps(request).encode()).hexdigest(), **json.loads(proc.stdout)))
raw = load(output)
if raw["request_sha256"] != hashlib.sha256(json.dumps(request).encode()).hexdigest():
    sys.exit("resume request differs from archived board evidence")
if raw["binary_hashes"] != load(here / "binary-manifest.json"):
    sys.exit("archived board runtime differs from frozen binary manifest")
rows = raw["rows"]
expected = {(a,r,n) for a in configs for r in range(1,4) for n in ("short","storage")}
expected.update({(a,0,"holdout") for a in configs})
if len(rows) != len(expected) or {(r["arm"],r["round"],r["prompt"]) for r in rows} != expected:
    sys.exit("incomplete paired board trial")
def good(r):
    q = oracle[r["prompt"]]
    return (r["exit_code"] == 0 and r["threads"] == 4 and r["eog"] is False and
            q["eval_count"] == len(r["output_ids"]) == 16 and q["done_reason"] == "length" and
            q["prompt_eval_count"] == len(r["prompt_ids"]) and r["prompt_ids"][0] == 2 and
            q["context"] == r["prompt_ids"][1:]+r["output_ids"] and
            q["response"].encode().hex() == r["delivered_hex"] and
            0 < r["prefill_s"] <= r["ttft_s"] < r["elapsed_s"])
if any(not good(r) for r in rows if r["arm"] == "parent"):
    sys.exit("incumbent failed the frozen output oracle")
passed = all(good(r) for r in rows if r["arm"] == "candidate")
summary = {"oracle_pass":passed,"search_prompts":2,"paired_rounds":3}
if passed:
    for arm in configs:
        search = [r for r in rows if r["arm"]==arm and r["round"]]
        rates = [32/sum(r["elapsed_s"] for r in search if r["round"]==i) for i in range(1,4)]
        summary[arm] = dict(rates=rates, median_tps=statistics.median(rates),
                            mean_prefill_ms=1000*statistics.mean(r["prefill_s"] for r in search),
                            mean_first_token_over_prefill_ms=1000*statistics.mean(r["ttft_s"]-r["prefill_s"] for r in search),
                            mean_intertoken_ms=1000*statistics.mean((r["elapsed_s"]-r["ttft_s"])/15 for r in search))
    ratios = [v/b for v,b in zip(summary["candidate"]["rates"],summary["parent"]["rates"])]
    summary.update(paired_ratios=ratios, median_paired_ratio=statistics.median(ratios))
promote = passed and min(ratios)>1 and statistics.median(ratios)>=1.03
save(args.out/"verdict.json", dict(promote=promote, summary=summary, output_sha256=hashlib.sha256(output.read_bytes()).hexdigest()))
