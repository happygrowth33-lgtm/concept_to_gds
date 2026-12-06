"""Summarize the three physical arms, keeping prompt-to-delivery, decode and cold staging separate."""
from collections import defaultdict
import argparse
import hashlib
import json
from pathlib import Path
import statistics

parser=argparse.ArgumentParser()
parser.add_argument("model_dir",type=Path)
args=parser.parse_args()
p=args.model_dir
meta=json.loads((p/"manifest.json").read_text())
q=json.loads((p/"qualification.json").read_text())
rows=[json.loads(x) for x in (p/"runs.jsonl").read_text().splitlines()]
if len(rows)!=21 or not q["verified_native"] or not q["oracle_pass"]: raise ValueError("qualification missing")
expected={(a,n,r) for a in ["external_cpu","control","pl"] for n in ["short","storage"] for r in (1,2,3)}
expected.update({(a,"holdout",0) for a in ["external_cpu","control","pl"]})
if {(x["arm"],x["prompt"],x["round"]) for x in rows}!=expected: raise ValueError("pairing mismatch")
arms={}
for arm in ["external_cpu","control","pl"]:
    selected=[x for x in rows if x["arm"]==arm]
    if any(not x["oracle_pass"] or len(x["output_ids"])!=16 or x["verified_native"] for x in selected):
        raise ValueError("trace gate mismatch")
    rated=[x for x in selected if x["round"]]
    rates=[32/sum(x["elapsed_s"] for x in rated if x["round"]==i) for i in (1,2,3)]
    arms[arm]=dict(round_tps=rates,median_tps=statistics.median(rates),
                   mean_prefill_ms=1000*statistics.mean(x["prefill_s"] for x in rated),
                   mean_ttft_ms=1000*statistics.mean(x["ttft_s"] for x in rated),
                   mean_itl_ms=1000*statistics.mean((x["elapsed_s"]-x["ttft_s"])/15 for x in rated))
paired={}
for other in ("external_cpu","control"):
    ratios=[v/c for v,c in zip(arms["pl"]["round_tps"],arms[other]["round_tps"])]
    paired[other]=dict(ratios=ratios,median_ratio=statistics.median(ratios),
                       passed_rate_gate=min(ratios)>1 and statistics.median(ratios)>=1.03)
hw=defaultdict(int)
pl=[x for x in rows if x["arm"]=="pl" and x["round"]]
for row in pl:
    for phase in ("prefill","decode"):
        for key,value in row["dma"][phase].items():
            if isinstance(value,int): hw[key]+=value
result=dict(kind=meta["kind"],qualified_queries=len(rows)+1,workload="2 prompts × 3 rounds; 16 tokens/request",
            hash_sha256=hashlib.sha256((p/"runs.jsonl").read_bytes()).hexdigest(),
            arms=arms,paired=paired,
            timed_hardware_counters=dict(hw),firmware=meta["bitstream_sha256"])
if meta["kind"] in ("KHH1", "KHH2"):
    result["certified"]=sum(x["hook"][phase]["certified"] for x in pl for phase in ("prefill","decode"))
    result["fallback"]=sum(x["hook"][phase]["fallback"] for x in pl for phase in ("prefill","decode"))
print(json.dumps(result,indent=2))
