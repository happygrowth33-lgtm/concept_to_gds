"""Physical FFN data movement and latency, separately from app and warmup."""
from pathlib import Path
from statistics import median
import argparse
import json

parser=argparse.ArgumentParser()
parser.add_argument('runs',type=Path)
args=parser.parse_args()
data=[json.loads(s) for s in args.runs.read_text().splitlines()]
def counters(x,k):
    return sum(v[k] for v in x['pfl_launch'])
summary={}
for prompt in ('short','storage','holdout'):
    case={}
    for arm in ('head','prefill'):
        selected=[x for x in data if x['prompt']==prompt and x['arm']==arm and not x['verified']]
        assert len(selected)==(1 if prompt=='holdout' else 3)
        case[arm]={
            'cases':len(selected),
            'per_prompt_median_app_tokens_s':median(16/x['elapsed_s'] for x in selected),
            'prefill_median_s':median(x['prefill_s'] for x in selected),
            'ttft_median_s':median(x['ttft_s'] for x in selected),
            'decode_median_tokens_s':median(15/(x['elapsed_s']-x['ttft_s']) for x in selected),
        }
        if arm=='prefill':
            case[arm]['per_prompt_counters']={k:counters(selected[0],k) for k in ('outputs','bytes','result_bytes','result_words','weight_beats','act_beats')}
            case[arm]['per_prompt_median_ms']={k:median(counters(x,k) for x in selected)/1e6 for k in (
                'quant_ns','stage_ns','pack_ns','device_ns','return_ns','kernel_ns','ioctl_ns','submit_ns','convert_ns')}
            case[arm]['per_prompt_median_cycles']=median(counters(x,'cycles') for x in selected)
    summary[prompt]=case
print(json.dumps(summary,indent=2))
