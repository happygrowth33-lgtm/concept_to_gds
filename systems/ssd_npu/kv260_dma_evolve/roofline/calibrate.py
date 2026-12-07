"""Fit actual KHH2 bytes/cycle on round 1 only; report future-round and held-out residuals."""
import argparse
import json
from pathlib import Path
from statistics import mean

def score(rows,hz):
    observed={}
    for row in rows:
        if row['arm']!='head' or row.get('shadow') or row['round']<0:continue
        phases=[d for d in row['device']['KHH_DMA'] if d['phase'] in ('prefill','decode')]
        hooks=[h for h in row['device']['KHH_HOOK'] if h['phase'] in ('prefill','decode')]
        if not row['exact'] or {p['phase'] for p in phases}!={'prefill','decode'} or any(int(h['fallback']) or int(h['errors']) for h in hooks):
            raise ValueError('uncertified request')
        v={k:sum(int(d[k]) for d in phases) for k in ('bytes','cycles','calls','ioctl_ns','driver_ns')}
        if v['calls']!=16 or min(v.values())<=0:raise ValueError('incomplete counters')
        key=row['round'],row['prompt']
        if key in observed:raise ValueError('duplicate observation')
        observed[key]=v
    if set(observed)!={(r,n) for r in (1,2,3) for n in ('short','storage')}|{(0,'holdout')}:raise ValueError('cohort incomplete')
    fit=[observed[1,n] for n in ('short','storage')]
    nbytes=sum(v['bytes'] for v in fit)
    per_cycle=nbytes/sum(v['cycles'] for v in fit)
    per_ns=nbytes/sum(v['ioctl_ns'] for v in fit)
    test=[]
    for rd,n in [(2,'short'),(2,'storage'),(3,'short'),(3,'storage'),(0,'holdout')]:
        v=observed[rd,n]; pred=v['bytes']/per_cycle; pred_wall=v['bytes']/per_ns
        test.append(dict(round=rd,prompt=n,**v,predicted_cycles=pred,cycle_error_pct=(pred/v['cycles']-1)*100,
                         predicted_ioctl_ns=pred_wall,ioctl_error_pct=(pred_wall/v['ioctl_ns']-1)*100))
    return dict(fit_partition='round 1, short and storage, warmup excluded',clock_hz=hz,fit_observations=fit,
                fit_bytes_per_cycle=per_cycle,fit_effective_fabric_GBps=per_cycle*hz/1e9,fit_ioctl_GBps=per_ns,
                prior_hypothetical_GBps=11.8,prior_ideal_weight_scan_ms=178257920/11.8e6,
                projected_weight_scan_recalibrated_ms=178257920/(per_cycle*hz)*1e3,
                crosscheck=test,worst_abs_held_back_cycles_error_pct=max(abs(v['cycle_error_pct']) for v in test),
                worst_abs_held_back_ioctl_error_pct=max(abs(v['ioctl_error_pct']) for v in test))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs',type=Path);parser.add_argument('--clock-hz',type=float,required=True)
    args=parser.parse_args()
    print(json.dumps(score([json.loads(l) for l in args.runs.read_text().splitlines()],args.clock_hz),indent=2))
