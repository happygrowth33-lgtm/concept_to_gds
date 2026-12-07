"""Build conspicuously synthetic PFL records to test command counts; never board results."""
import copy
import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import check_events
from paired_times import summarize

here=Path(__file__).resolve().parent
prior=here.parent.parent/"kv260-max-campaign/khh1-img-02-213m/physical/model/runs.jsonl"
source=[r for r in map(json.loads,prior.read_text().splitlines()) if r["arm"]=="pl"]
records=[]
for raw in source:
    for arm in ("head","prefill"):
        rec = {**raw, "arm":arm,"verified":False, "exact":True, "head_decision":raw["hook"],
               "head_dma":raw["dma"], "pfl_launch":[], "pfl_native":[], "pfl_apply":[],
               "started_at":raw["finished_at"], "synthetic_pfl_events":True}
        n=len(rec["prompt_ids"])
        for i,role in enumerate(("up","gate")):
            if arm == "head":
                rec["pfl_native"].append(dict(role=role,positions=n,native_skipped=0))
            else:
                rec["pfl_apply"].append(dict(role=role,positions=n,native_skipped=1,
                                             same_pair=i,returned=n*2048))
        if arm=="prefill":
            for first in range(0,n,8):
                b=min(n-first,8)
                rec["pfl_launch"].append(dict(first=first,batch=b,backend="physical",rows=4096,
                    outputs=b*4096,checked=0,flags=0,bytes=688*b+4096*680,act_beats=b*43,
                    weight_beats=174080,result_bytes=b*32768,result_words=b*8192,cycles=1,
                    device_ns=10,return_ns=12,kernel_ns=30,ioctl_ns=33,submit_ns=44,
                    stage_ns=2,pack_ns=1,convert_ns=1,quant_ns=1,audit_ns=0))
        records.append(rec)
for prompt in ("short","storage","holdout"):
    rec=copy.deepcopy(next(r for r in records if r["prompt"]==prompt and r["arm"]=="prefill"))
    rec.update(verified=True,round=0)
    for x in rec["pfl_launch"]:
        x["checked"]=x["outputs"]
    records.append(rec)


def run(label, mutated, expected_pass):
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"records.jsonl"
        path.write_text("".join(json.dumps(r)+"\n" for r in mutated))
        stream=StringIO()
        with redirect_stdout(stream):
            code=check_events.run_combo_cli(str(path),True)
        errors=[line.strip() for line in stream.getvalue().splitlines() if "ERROR:" in line]
    assert (code==0) == expected_pass, (label,errors)
    print(json.dumps(dict(test=label,synthetic_pfl=True,passed=code==0,errors=errors)))

run("correct_6_28_19_and_qualifications",records,True)
assert abs(summarize(records)["ratio_of_median_rate_gain_pct"]) < 1e-10
for label in ("missing_launch", "false_same_pair", "wrong_positions", "mock_backend",
              "parity_mismatch_with_exact_output","wrong_token_ids"):
    mutated=copy.deepcopy(records)
    rec=next(r for r in mutated if r["arm"]=="prefill" and r["prompt"]=="storage")
    if label=="missing_launch":
        rec["pfl_launch"].pop()
    elif label=="false_same_pair":
        rec["pfl_apply"][0]["same_pair"]=1
    elif label=="wrong_positions":
        rec["pfl_apply"][0]["positions"]-=1
    elif label=="mock_backend":
        rec["pfl_launch"][0]["backend"]="mock"
    elif label=="parity_mismatch_with_exact_output":
        # Each synthetic arm has a self-consistent certified+fallback count.
        rec["head_decision"]=copy.deepcopy(rec["head_decision"])
        rec["head_decision"]["decode"].update(certified=14,fallback=1)
    elif label=="wrong_token_ids":
        rec["output_ids"]=list(rec["output_ids"])
        rec["output_ids"][0]+=1
    run(label,mutated,False)
