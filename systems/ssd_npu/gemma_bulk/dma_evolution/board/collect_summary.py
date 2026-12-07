"""Cohort statistics from full-model receipts. Variants share prompt and round."""
from pathlib import Path
import argparse
import statistics
import json

p=argparse.ArgumentParser()
p.add_argument('runs',type=Path)
p.add_argument('parent')
p.add_argument('candidate')
args=p.parse_args()
records=[json.loads(x) for x in args.runs.read_text().splitlines()]
assert all(x['exact'] for x in records)
arms={}
for selected in (args.parent,args.candidate):
    grouped=[]
    for n in sorted(set(x['round'] for x in records if x['round']>0)):
        z=[x for x in records if x['arm']==selected and x['round']==n]
        assert sorted(x['prompt'] for x in z)==['short','storage']
        grouped.append(dict(rate=32/sum(x['elapsed_s'] for x in z),tail=30/sum(x['elapsed_s']-x['ttft_s'] for x in z),
                         ttft={x['prompt']:x['ttft_s'] for x in z},prefill={x['prompt']:x['prefill_s'] for x in z}))
    arms[selected]=dict(rounds=grouped,median=statistics.median(v['rate'] for v in grouped),tail_median=statistics.median(v['tail'] for v in grouped))
matched=[y['rate']/x['rate'] -1 for x,y in zip(arms[args.parent]['rounds'],arms[args.candidate]['rounds'])]
print(json.dumps({'arms':arms,'records':len(records),'paired_gains':matched,'median_paired':statistics.median(matched)},indent=2))
