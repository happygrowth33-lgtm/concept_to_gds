"""Estimate host boundary contributions from actual requests without double-counting nested timers."""
import json
from collections import defaultdict
from pathlib import Path
from statistics import median

ROOT=Path(__file__).resolve().parent
SEED=ROOT.parent/'kv260_live_ffn/combined/model/runs.jsonl'

def from_rows(rows):
    pairs=defaultdict(dict)
    for r in rows:
        if r['round']>0 and r['prompt'] in ('short','storage'):
            k=(r['round'],r['prompt'])
            if r['arm'] in pairs[k]:
                raise ValueError('duplicate paired row')
            pairs[k][r['arm']]=r
    rounds=[]
    for i in sorted({k[0] for k in pairs}):
        host=candidate=0.0
        parts=defaultdict(float)
        for n in ('short','storage'):
            head,pl=(pairs[i,n][a] for a in ('head','prefill'))
            host+=head['elapsed_s']; candidate+=pl['elapsed_s']
            for t in pl['pfl_launch']:
                device=t['device_ns']; ret=t['return_ns']
                kernel=t['kernel_ns']; ioctl=t['ioctl_ns']; submit=t['submit_ns']
                if not (0<=device+ret<=kernel<=ioctl<=submit):
                    raise ValueError('inconsistent nested timing')
                for key,val in [('device',device),('return',ret),('other_kernel',kernel-device-ret),('outside_kernel_in_ioctl',ioctl-kernel),('outside_ioctl_in_submit',submit-ioctl)]:
                    parts[key]+=val/1e9
        rounds.append(dict(round=i,head_s=host,pfl_s=candidate,stages_s=dict(parts),
                           zero_return_gain_vs_mmio=candidate/(candidate-parts['return'])-1,
                           zero_return_gain_vs_native=host/(candidate-parts['return'])-1))
    if len(rounds)<3:
        raise ValueError('need at least three complete rounds')
    return dict(scope='Prior 4-worker hardware observations. Counterfactual holds all other intervals fixed; no DMA observation.',rounds=rounds,
                median_component_ms={k:round(1000*median(r['stages_s'][k] for r in rounds),6) for k in rounds[0]['stages_s']},
                median_zero_return_gain_vs_mmio=median(r['zero_return_gain_vs_mmio'] for r in rounds),
                median_zero_return_gain_vs_native=median(r['zero_return_gain_vs_native'] for r in rounds))

if __name__=='__main__':
    print(json.dumps(from_rows([json.loads(l) for l in SEED.read_text().splitlines()]),indent=2))
