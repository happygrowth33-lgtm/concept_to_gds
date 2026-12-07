"""Recompute the two-prompt end-to-end, TTFT and post-first rates from physical JSONL."""
import argparse
import json
import statistics
from pathlib import Path

parser=argparse.ArgumentParser()
parser.add_argument('runs',type=Path)
args=parser.parse_args()
samples=[json.loads(line) for line in args.runs.read_text().splitlines()]
assert all(x["exact"] for x in samples)
rates={}
for arm in sorted({x['arm'] for x in samples}):
    rounds=[]
    for r in (1,2,3):
        pair=[x for x in samples if x['round']==r and x['arm']==arm]
        assert sorted(x['prompt'] for x in pair)==['short','storage']
        n=sum(len(x['output_ids']) for x in pair)
        seconds=sum(x['elapsed_s'] for x in pair)
        after=sum(x['elapsed_s']-x['ttft_s'] for x in pair)
        rounds.append(dict(round=r,tokens_per_s=n/seconds,decode_tokens_per_s=(n-2)/after,
                           ttft_s={x['prompt']:x['ttft_s'] for x in pair},prefill_s={x['prompt']:x['prefill_s'] for x in pair}))
    rates[arm]=dict(rounds=rounds,median_tokens_s=statistics.median(x['tokens_per_s'] for x in rounds),
                    median_decode_tokens_s=statistics.median(x['decode_tokens_per_s'] for x in rounds))
parent='cpu' if 'cpu' in rates else 'head'
child='head' if 'cpu' in rates else 'prefill'
improvements=[c['tokens_per_s']/p['tokens_per_s']-1 for c,p in zip(rates[child]['rounds'],rates[parent]['rounds'])]
print(json.dumps(dict(exact_runs=len(samples),arms=rates,matched_rate_improvements=improvements,
                      median_matched_improvement=statistics.median(improvements)),indent=2))
