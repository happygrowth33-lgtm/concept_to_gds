"""Release a preliminary read-only dispatch from a completed same-environment acquisition."""
import hashlib
import json
from pathlib import Path
from stage_profile import from_rows
from statistics import median

def verify(base,here):
    model=base/'model' if (base/'model').is_dir() else base
    manifest=json.loads((model/'manifest.json').read_bytes())
    c=json.loads((here/'contract.json').read_bytes())
    if (manifest['model_sha256']!=c['model_sha256'] or str(manifest['cpu_khz'])!='1333333' or
            manifest['firmware_sha256']!='3d36ca6e0d4d78013b3a5eee3b2548a3786541210d7ef5604be30dbc434454b6' or not manifest.get('end')):
        raise ValueError('incomplete or wrong baseline environment')
    source=model/'runs.jsonl'
    rows=[json.loads(l) for l in source.read_text().splitlines()]
    prior=here.parent/'kv260_live_ffn'
    ref=json.loads((prior/'contract.json').read_bytes())['oracle']
    holdout=json.loads((here.parent/'kv260_max_campaign/evidence/replay/holdout.json').read_bytes())['response']
    observed={}
    for row in rows:
        k=(row['round'],row['arm'],row['prompt'],row['verified'])
        if k in observed or row['threads']!=3 or row['poll']!=0 or row['pool']!='pinned' or row['eog'] or len(row['output_ids'])!=16:
            raise ValueError('request settings')
        if row['prompt']=='holdout':
            if row['prompt_ids'][1:]+row['output_ids']!=holdout['context'] or row['delivered_hex']!=holdout['response'].encode().hex():
                raise ValueError('holdout oracle')
        else:
            exp=ref[row['prompt']]
            if any(row[f]!=exp[f] for f in ('prompt_ids','output_ids','delivered_hex','eog')):
                raise ValueError('oracle')
        for phase,n in [('warmup',1),('prefill',1),('decode',15)]:
            d=row['head_decision'][phase]
            if d['calls']!=n or d['certified']!=n or d['errors'] or d['fallback']:raise ValueError('head flags')
        observed[k]=row
    plan={(i,a,n,False) for i in (1,2,3) for a in ('head','prefill') for n in ('short','storage')}
    plan|={(0,'prefill',n,True) for n in ('short','storage','holdout')}|{(0,a,'holdout',False) for a in ('head','prefill')}
    if set(observed)!=plan:raise ValueError('cohort completeness')
    profile=from_rows(rows)
    r=profile['rounds']
    profile.update(scope='Measured 3-worker baseline: head native vs head+PFL MMIO; zero-cost projections are estimates.',raw_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                   measured_head_tok_s=median(32/x['head_s'] for x in r),measured_mmio_tok_s=median(32/x['pfl_s'] for x in r),
                   median_paired_mmio_vs_native=median(x['head_s']/x['pfl_s']-1 for x in r),oracle_requests=len(rows))
    key=max(profile['median_component_ms'],key=profile['median_component_ms'].get)
    profile['next_measurement']={'largest_exclusive_component':key,'experiment':'time the same-image DMA result path and native comparison; retain native if product objective fails','champion_changed':False}
    return profile

if __name__=='__main__':
    import argparse
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('folder',type=Path)
    print(json.dumps(verify(args.parse_args().folder,Path(__file__).resolve().parent),indent=2))
