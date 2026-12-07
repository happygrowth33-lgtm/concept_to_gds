"""Recompute CPU-only delivery rates and verify filtered profile traces when provided."""
import argparse
import gzip
import json
import re
from collections import Counter
from pathlib import Path
from statistics import mean, median
from check import check_reference, read_rows, validate_tokens

def check(condition, message):
    if not condition:
        raise ValueError(message)

def profile(path, positions, decode_steps=15):
    counts = Counter()
    wall = Counter()
    targeted = Counter()
    with gzip.open(path, 'rt') as f:
        for index, line in enumerate(f):
            tag, *entries = line.split()
            check(tag == 'GEMMA_FFN', 'unexpected event')
            d = dict(entry.split('=', 1) for entry in entries)
            check(set(d)==set('i phase weight K N M type t0 t1 t2 t3'.split()), 'unexpected event fields')
            check(int(d['i'])==index and d['type']=='q8_0', 'event order or type')
            layer, op = re.fullmatch(r'blk\.(\d+)\.ffn_(gate|up|down)\.weight', d['weight']).groups()
            layer = int(layer)
            phase = d['phase']
            k, n, m = (int(d[field]) for field in ('K','N','M'))
            check((k,n)==((2048,640) if op=='down' else (640,2048)), 'weight shape')
            check(m==(positions if phase=='prefill' and layer<17 else 1), 'activation shape')
            lanes = [tuple(map(int,d[f't{i}'].split(','))) for i in range(4)]
            check(all(len(l)==5 and l[0]>0 and l==tuple(sorted(l)) for l in lanes), 'timestamps')
            check(max(l[2] for l in lanes)<=min(l[3] for l in lanes), 'quantization barrier')
            ns = max(l[-1] for l in lanes)-min(l[0] for l in lanes)
            counts[phase,layer,op] += 1
            wall[phase] += ns
            if layer==0 and op in ('gate','up'):
                targeted[phase] += ns
    expected = {(phase,layer,op):num for phase,num in [('warmup',1),('prefill',1),('decode',decode_steps)]
                for layer in range(18) for op in ('gate','up','down') if num}
    check(counts==expected, 'incomplete operator coverage')
    return {'events':sum(counts.values()),'sum_op_envelopes_ns':dict(wall),
            'layer0_gate_plus_up_envelope_ns':dict(targeted)}

def verify(path, trace_dir):
    oracle = check_reference()
    rows = read_rows(path)
    for row in rows:
        validate_tokens(row, oracle)
        check(0<row['prefill_s']<=row['ttft_s']<row['elapsed_s'], 'timing order')
    timed = [r for r in rows if r['arm']=='cpu' and r['round'] in (1,2,3)]
    check(len(timed)==6 and {(r['round'],r['prompt']) for r in timed}==
          {(i,p) for i in (1,2,3) for p in ('short','storage')}, 'timed pairs')
    check(len([r for r in rows if (r['arm'],r['prompt'],r['round'])==('cpu','holdout',0)])==1,'CPU holdout')
    rates = [32/sum(r['elapsed_s'] for r in timed if r['round']==i) for i in (1,2,3)]
    result = {'oracle_rows':len(rows),'e2e_round_output_tok_s':rates,'median_e2e_output_tok_s':median(rates),
              'mean_prefill_ms':1000*mean(r['prefill_s'] for r in timed),
              'mean_ttft_ms':1000*mean(r['ttft_s'] for r in timed),
              'pooled_post_first_tok_s':90/sum(r['elapsed_s']-r['ttft_s'] for r in timed)}
    if trace_dir:
        for name in ('short','storage','holdout'):
            off,on = [[r for r in rows if r['arm']==arm and r['prompt']==name and r['round']==0]
                      for arm in ('profile-off','profile-on')]
            check(len(on)==len(off)==1 and off[0]['profile_events']==0 and on[0]['profile_events']==918, 'profile pair')
            result.setdefault('profile',{})[name]=profile(trace_dir/(name+'.txt.gz'),len(on[0]['prompt_ids']))
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs',type=Path)
    parser.add_argument('--traces',type=Path)
    a=parser.parse_args()
    print(json.dumps(verify(a.runs,a.traces),indent=2))
