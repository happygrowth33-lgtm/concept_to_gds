"""Verify the two-arm physical KHH1 repeat following the stopped three-arm attempt."""
import argparse
from pathlib import Path
import json
from statistics import median, mean
from check import check_reference, read_rows, validate_tokens
from check_cpu import check

def verify(path,threads):
    rows=read_rows(path)
    layout=[]
    for rnd in (1,2,3):
        for index,name in enumerate(('short','storage')):
            for arm in (('head','cpu') if (rnd+index)%2 else ('cpu','head')):
                layout.append((rnd,arm,name,False))
    layout.extend([(0,'head','holdout',False),(0,'cpu','holdout',False),(-1,'head','short',True)])
    check(len(rows)==len(layout),'incorrect run count')
    oracle=check_reference()
    timed_work={'calls':0,'rows':0,'bytes':0,'cycles':0}
    for row,(rnd,arm,name,shadow) in zip(rows,layout):
        check((row['round'],row['arm'],row['prompt'],row['shadow'])==(rnd,arm,name,shadow),'plan mismatch')
        check(row['pinned'] is True,'unmatched thread-pool configuration')
        validate_tokens(row,oracle,threads)
        if threads==3:
            check(row.get("batch_threads")==3,"batch/decode team mismatch")
        check(0<row['prefill_s']<=row['ttft_s']<row['elapsed_s'],'application timer')
        dev=row['device']
        if arm=='cpu':
            check(not dev,'unexpected CPU fabric')
            continue
        for phase,n in [('warmup',1),('prefill',1),('decode',15)]:
            for tag in ('KHH_HOOK','KHH_DMA'):
                events=[d for d in dev[tag] if d['phase']==phase]
                check(len(events)==1,'missing hardware provenance')
                d=events[0]
                if tag=='KHH_HOOK':
                    check([int(d[k]) for k in ('calls','certified','fallback','errors','checked')]==
                          [n,n,0,0,n if shadow else 0], 'native fallback or shadow mismatch')
                else:
                    check([int(d[k]) for k in ('calls','rows','bytes','macs','flagged_calls')]==
                          [n,n*262144,n*178259296,n*262144*640,0] and int(d['cycles'])>0,'inconsistent DMA')
                    if rnd>0 and phase!='warmup':
                        for k in timed_work:
                            timed_work[k]+=int(d[k])
        check([int(d['token']) for d in dev['KHH_DECISION'] if d['phase']!='warmup']==row['output_ids'],'head decision stream')
    report={}
    for arm in ('cpu','head'):
        t=[r for r in rows if r['round']>0 and r['arm']==arm]
        rates=[32/sum(r['elapsed_s'] for r in t if r['round']==i) for i in (1,2,3)]
        report[arm]={'round_e2e_output_tok_s':rates,'median_e2e_output_tok_s':median(rates),
                     'mean_prefill_ms':1000*mean(r['prefill_s'] for r in t),
                     'mean_ttft_ms':1000*mean(r['ttft_s'] for r in t),
                     'pooled_after_first_tok_s':90/sum(r['elapsed_s']-r['ttft_s'] for r in t)}
    ratios=[x/y for x,y in zip(report['head']['round_e2e_output_tok_s'],report['cpu']['round_e2e_output_tok_s'])]
    return {'verified_rows':len(rows),'arm_metrics':report,'head_to_cpu_ratios':ratios,
            'paired_head_gain_pct':100*(median(ratios)-1),'timed_head_work':timed_work}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs',type=Path)
    parser.add_argument('--threads',type=int,choices=(3,4),default=4)
    a=parser.parse_args()
    print(json.dumps(verify(a.runs,a.threads),indent=2))
