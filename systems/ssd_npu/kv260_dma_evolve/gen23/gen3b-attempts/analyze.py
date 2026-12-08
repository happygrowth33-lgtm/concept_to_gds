"""Recompute published stage medians, request outcomes and paired gains for each attempt."""
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median

HERE=Path(__file__).resolve().parent
SSD=HERE.parents[2]


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def measures(r):
    tail=r["elapsed_s"]-r["ttft_s"]
    result={"elapsed_ms":1000*r["elapsed_s"],"ttft_ms":1000*r["ttft_s"],"prefill_ms":1000*r["prefill_s"],
            "tail15_ms":1000*tail,"tail_ms_per_token":1000*tail/15,"tail_tokens_per_s":15/tail}
    for name,n in r["pfl"].items():
        if name.endswith("_ns"):
            result[name[:-3]+"_ms"]=n/1e6
    for role,g in r["role"].items():
        result[role+"_wall_ms"]=g["wall_ns"]/1e6
    result["graph_publish_ms"]=sum(g["publish_ns"] for g in r["role"].values())/1e6
    for phase in ("prefill","decode"):
        result["head_"+phase+"_ioctl_ms"]=r["khh"][phase]["ioctl_ns"]/1e6
        result["head_"+phase+"_driver_ms"]=r["khh"][phase]["driver_ns"]/1e6
    return result


def run():
    control=read(HERE/"control.json")
    reference=read(HERE.parent/"gen3b-physical/physical.json")
    assert control["runtime_input_sha256"]==reference["runtime_input_sha256"] and control["schedule"]==reference["request_schedule"]
    assert control["program_sha256"]==reference["trial_sha256"] and control["libc6"]=="2.35-0ubuntu3.18"
    assert [x["cohort"] for x in control["attempts"]]==["diagnostic_contended","quiet"]
    assert all(x["workload_exit"]==x["restoration_exit"]==0 and x["inventory_count"]==155 for x in control["attempts"])
    files={"ollama.json":SSD/"gemma_board/evidence/ollama.json","holdout.json":SSD/"kv260_max_campaign/evidence/replay/holdout.json"}
    for name,p in files.items():
        assert hashlib.sha256(p.read_bytes()).hexdigest()==control["oracle_sha256"][name]
    oracle=dict(read(files["ollama.json"])["prompts"],holdout=read(files["holdout.json"]))
    stages=rows(HERE/"stage-totals.jsonl")
    assert len(stages)==24
    analysis={}
    for attempt,requests in enumerate((rows(HERE.parent/"gen3b-physical/requests.jsonl"),rows(HERE/"attempt02-requests.jsonl")),1):
        assert len(requests)==20 and [r["label"] for r in requests]==control["schedule"]
        noisy=[]
        for r in requests:
            expected=oracle[r["prompt"]]["response"]
            assert len(r["output_ids"])==16 and [2]+expected["context"]==r["prompt_ids"]+r["output_ids"]
            assert r["status"]=="ok" and not r["eog"] and r["delivered_hex"]==expected["response"].encode().hex()
            sample=r["cpu_sample"]; total=sum(sample["busy_fraction"][f"cpu{i}"] for i in range(3))
            assert math.isclose(total,sample["busy_cores_0_2"]) and (total<=.15)==sample["quiet"]
            if r["round"]>0 and not sample["quiet"]: noisy.append(r["label"])
        assert noisy == (["1-storage-q0-neon"] if attempt==1 else [])
        assert sum(r["qualify"] for r in requests)==6 and sum(r["round"]>0 for r in requests)==12
        assert sum(r["prompt"]=="holdout" for r in requests)==4
        by_label={r["label"]:r for r in requests}
        active=[r for r in stages if r["attempt"]==attempt]
        for r in active:
            raw=by_label[r["label"]]
            for k in ("elapsed_s","ttft_s","prefill_s","stderr_sha256","round","arm","prompt"):
                assert r[k]==raw[k]
            assert raw["counts"]["PFL"]["convert_ns"]==r["pfl"]["convert_ns"]
            assert raw["counts"]["PFL"]["cycles"]==r["pfl"]["cycles"]
            assert r["tile_count"]==raw["counts"]["PFL"]["tiles"]==17*math.ceil(len(raw["prompt_ids"])/8)
        prompt_stats={}
        for prompt in ("short","storage"):
            chosen=[r for r in active if r["prompt"]==prompt]
            arms=[[measures(r) for r in sorted((r for r in chosen if r["arm"]==a),key=lambda r:r["round"])]
                  for a in ("q0-scalar","q0-neon")]
            s,n=arms
            assert len(s)==len(n)==3
            prompt_stats[prompt]={}
            for k in s[0]:
                deltas=[b[k]-a[k] if k=="tail_tokens_per_s" else a[k]-b[k] for a,b in zip(s,n)]
                prompt_stats[prompt][k]={"scalar_median":median(x[k] for x in s),"neon_median":median(x[k] for x in n),
                                          "paired_deltas":deltas,"median_paired_delta":median(deltas)}
        grouped={}
        for arm in ("q0-scalar","q0-neon"):
            rates=[];tails=[]
            for n in (1,2,3):
                pair=[r for r in requests if r["round"]==n and r["arm"]==arm]
                rates.append(32/sum(r["elapsed_s"] for r in pair));tails.append(30/sum(r["elapsed_s"]-r["ttft_s"] for r in pair))
            assert control["observed_medians"][attempt-1][arm]=={"median_delivered_tokens_per_s":median(rates),
                                                                "median_decode_tokens_per_s":median(tails)}
            grouped[arm]={"delivered":rates,"decode":tails}
        gain={k:[100*(y/x-1) for x,y in zip(grouped["q0-scalar"][k],grouped["q0-neon"][k])] for k in ("delivered","decode")}
        if attempt==2:
            for k,g in gain.items():
                assert g==control["qualified_pair"][k+"_percent"] and median(g)==control["qualified_pair"]["median_"+k+"_percent"]
        analysis[str(attempt)]={"per_prompt":prompt_stats,"whole_request_round_rates":grouped,"paired_percent":gain}
    return analysis


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--check",action="store_true");args=p.parse_args()
    content=json.dumps(run(),sort_keys=True,indent=2)+"\n"
    if args.check:
        assert (HERE/"stage-analysis.json").read_text()==content
        print("PASS 40 requests, both independent attempt medians, 24 stage rows, all per-prompt paired differences")
    else:print(content,end="")
