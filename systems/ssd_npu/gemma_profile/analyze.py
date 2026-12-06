"""Recompute application and phase shares and Amdahl ceilings from board records."""
import json
from pathlib import Path
import statistics
here=Path(__file__).resolve().parent
metadata, *rows=[json.loads(x) for x in (here/"evidence/runs.jsonl").read_text().splitlines()]
if len(rows)!=12: raise ValueError("expected 12 paired application traces")
control=[r for r in rows if r["arm"]=="control"]
prof=[r for r in rows if r["arm"]=="profile"]
def rates(group):
    return [32/sum(r["elapsed_s"] for r in group if r["round"]==i) for i in (1,2,3)]
result={"control_rates":rates(control),"profile_rates":rates(prof)}
result["profile_over_control_latency_ratio"]=statistics.median(a/b for a,b in zip(result["control_rates"],result["profile_rates"]))
groups=list(prof[0]["counters"]["decode"])
app=sum(r["elapsed_s"] for r in prof)
result["phase"]={}
for phase in ["prefill","decode"]:
    wall=sum(r["prefill_s"] if phase=="prefill" else r["elapsed_s"]-r["ttft_s"] for r in prof)
    count=sum(1 if phase=="prefill" else len(r["output_ids"])-1 for r in prof)
    result["phase"][phase]={}
    graph=0
    for group in groups:
        t=sum(r["counters"][phase][group]["ns"]*1e-9 for r in prof)
        graph+=t
        result["phase"][phase][group]=dict(ms_per_forward=1000*t/count, phase_pct=100*t/wall, app_pct=100*t/app)
    result["phase"][phase]["outside_graph"]=dict(ms_per_forward=(wall-graph)*1000/count,phase_pct=100*(wall-graph)/wall,app_pct=(wall-graph)*100/app)
result["app_pct"]={k:sum(result["phase"][p][k]["app_pct"] for p in ("prefill","decode")) for k in groups}
result["app_pct"]["outside_graph"]=100-sum(result["app_pct"].values())
head=prof[0]["counters"]["decode"]["head"]
head_s=(head["ns"]*1e-9)/head["calls"]
head_s=result["phase"]["decode"]["head"]["ms_per_forward"]/1000
bytes_per=head["weight_bytes"]/head["calls"]
base=statistics.median(result["control_rates"])
f=result["app_pct"]["head"]/100
result["head"]={"k":head["k"],"n":head["n"],"weight_bytes_per_call":int(bytes_per),
               "minimum_GB_s_match":bytes_per/head_s/1e9,"minimum_GMAC_s_match":head["k"]*head["n"]/head_s/1e9,
               "assumed_2x_tokens_s":base/(1-f+f/2),"ideal_unlimited_tokens_s":base/(1-f),"ideal_unlimited_speedup":1/(1-f)}
print(json.dumps(result,indent=2))
