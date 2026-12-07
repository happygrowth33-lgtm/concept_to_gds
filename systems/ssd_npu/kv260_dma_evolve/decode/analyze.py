import csv,hashlib,json,statistics
from collections import defaultdict
from pathlib import Path
root=next(d for d in Path(__file__).resolve().parents if (d/'build/kv260-gemma-board/build/local/model.gguf').is_file())
ident=json.loads(Path('inputs.json').read_text())
cases=ident['cases']
sweeps=defaultdict(list)
with Path('passes.csv').open() as fh:
    for r in csv.DictReader(fh):
        r={k:int(v) for k,v in r.items()}
        sweeps[r['bits'],r['group'],r['seed']].append(r)
summary=[]
for (bits,group,seed),rows in sweeps.items():
    assert len(rows)==32 and all(r['certified']==1 and r['first']==cases[r['case']][2] for r in rows)
    bus=[r['ideal_dual_port_cycles'] for r in rows]
    summary.append(dict(bits=bits,group=group,seed=seed,cycles_mean=statistics.mean(bus),
       cycles_min=min(bus),cycles_max=max(bus),survivor_rows_mean=statistics.mean((r['groups0']+r['groups1'])*group for r in rows),
       table_bytes=8*262144//group,traffic_bytes_mean=statistics.mean(r['weight_bytes']+r['activation_bytes']+r['seed_bytes'] for r in rows)))
r=sweeps[5,32,2]
cycles_by_prompt=defaultdict(int)
for c in r:cycles_by_prompt[cases[c['case']][0]]+=c['ideal_dual_port_cycles']
assert set(cycles_by_prompt)=={'short','storage'}
def application_window(prior):
    runs=list(map(json.loads,prior.read_text().splitlines()))
    clock=32/15*99999999
    rounds=[]
    for rnd in (1,2,3):
        pair=[rec for rec in runs if rec['round']==rnd and rec['arm']=='head']
        assert len(pair)==2 and all(rec['output_ids']==[x[2] for x in cases if x[0]==rec['prompt']] for rec in pair)
        wall=sum(rec['elapsed_s'] for rec in pair)
        existing=sum(int(ph['cycles']) for rec in pair for ph in rec['device']['KHH_DMA'] if ph['phase']!='warmup')
        new_cycles=sum(cycles_by_prompt.values())
        saved=existing/clock-new_cycles/clock
        rounds.append(dict(round=rnd,baseline_pairs_s=wall,old_fabric_s=existing/clock,
            candidate_ideal_s=new_cycles/clock,saved_s=saved,
            idealized_gain_pct=100*(wall/(wall-saved)-1),
            extra_candidate_overhead_budget_for_3pct_ms=1000*(saved-wall*(1-1/1.03))))
    return rounds
result=dict(total_row_bound_checks=32*262144*4,case_config_replays=32*len(summary),
    sweep=sorted(summary,key=lambda x:x['cycles_mean']),baseline_dual_port_cycles=5570603,
    selected=next(x for x in summary if (x['bits'],x['group'],x['seed'])==(5,32,2)),
    idealized_app_scenarios={})
for run_name in ["baseline213","three213"]:
    prior=root/f'build/kv260-gemma-live-ffn/board/{run_name}/model/runs.jsonl'
    result["idealized_app_scenarios"][run_name]=dict(rounds=application_window(prior),
       source_sha256=hashlib.sha256(prior.read_bytes()).hexdigest())
Path('summary.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result['idealized_app_scenarios'],indent=2))
