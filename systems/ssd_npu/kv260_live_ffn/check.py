"""Independently verify the archived model oracle, board receipts and measurement units."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
SYSTEM = HERE.parent
HIST = SYSTEM / 'kv260_max_campaign/evidence/khh1-img-02-213m-model'

def read(path):
    return json.loads(path.read_text())

def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def check_reference():
    contract = read(HERE/'contract.json')
    for name,sha in contract['inputs'].items():
        if digest(SYSTEM/name) != sha:
            raise ValueError(f'reference hash mismatch: {name}')
    oracle = dict(contract['oracle'])
    old = next(r for r in read_rows(HIST/'model/runs.jsonl') if r['arm']=='external_cpu' and r['prompt']=='holdout')
    ext = read(SYSTEM/'kv260_max_campaign/evidence/replay/holdout.json')['response']
    if ext['response'].encode().hex()!=old['delivered_hex'] or ext['context']!=old['prompt_ids'][1:]+old['output_ids']:
        raise ValueError('external held-out bytes differ from native reference')
    oracle['holdout'] = {k:old[k] for k in ('prompt_ids','output_ids','delivered_hex','eog')}
    return oracle

def validate_tokens(row,oracle,threads=4):
    expected = oracle[row['prompt']]
    for field in ('prompt_ids','output_ids','delivered_hex','eog'):
        if row[field] != expected[field]:
            raise ValueError(f"{row['arm']} round {row['round']} {row['prompt']} {field}")
    if row['threads']!=threads or len(row['output_ids'])!=16 or row.get('oracle_pass') is False:
        raise ValueError('runtime or output contract mismatch')

def read_head(base,oracle):
    model = base/'model'
    rows = read_rows(model/'runs.jsonl')
    if len(rows)!=21:
        raise ValueError('expected eighteen timed requests and three held-out requests')
    for row in rows:
        validate_tokens(row,oracle)
    shadow=read(model/'qualification.json')
    validate_tokens(shadow,oracle)
    if not shadow['verified_native']:
        raise ValueError('missing native qualification')
    timed=[r for r in rows if r['round'] in (1,2,3)]
    if len({(r['arm'],r['round'],r['prompt']) for r in timed})!=18:
        raise ValueError('missing or duplicate timed request')
    if len({r['arm'] for r in rows if r['prompt']=='holdout' and r['round']==0})!=3:
        raise ValueError('missing holdout arm')
    report={}
    for arm in ('external_cpu','control','pl'):
        sample=[r for r in timed if r['arm']==arm]
        rates=[]
        for i in (1,2,3):
            pair=[r for r in sample if r['round']==i]
            if {r['prompt'] for r in pair}!={'short','storage'}:
                raise ValueError('incomplete round')
            rates.append(32/sum(r['elapsed_s'] for r in pair))
        for row in sample:
            if not (0<=row['prefill_s']<=row['ttft_s']<row['elapsed_s']):
                raise ValueError('invalid timing boundaries')
        report[arm]={'round_e2e_delivered_tok_s':rates,'median_e2e_delivered_tok_s':median(rates),
                     'mean_ttft_ms':mean(r['ttft_s'] for r in sample)*1000,
                     'mean_prefill_ms':mean(r['prefill_s'] for r in sample)*1000,
                     'pooled_post_first_tok_s':sum(len(r['output_ids'])-1 for r in sample)/sum(r['elapsed_s']-r['ttft_s'] for r in sample)}
    ratios={}
    for arm in ('external_cpu','control'):
        r=[x/y for x,y in zip(report['pl']['round_e2e_delivered_tok_s'],report[arm]['round_e2e_delivered_tok_s'])]
        ratios[arm]={'round_ratios':r,'median_relative_gain_percent':100*(median(r)-1)}
    counters={k:0 for k in ('calls','rows','macs','bytes','cycles','flagged_calls')}
    for row in (r for r in timed if r['arm']=='pl'):
        for phase,expected in [('prefill',1),('decode',15)]:
            hook=row['hook'][phase];dma=row['dma'][phase]
            if (hook['calls'],hook['certified'],hook['fallback'],hook['errors'])!=(expected,expected,0,0):
                raise ValueError('output-head software counters do not certify timed work')
            if dma['calls']!=expected or dma['rows']!=expected*262144 or dma['macs']!=expected*262144*640 or dma['cycles']<=0 or dma['bytes']<=0 or dma['flagged_calls']!=0:
                raise ValueError('output-head hardware counters are inconsistent')
            for k in counters:counters[k]+=dma[k]
    manifest=read(model/'manifest.json')
    if manifest['kind']!='KHH1' or manifest['bitstream_sha256']!='fa270649d544626eed8df360c90759aba8f40e0bb8af0dc23b93cd2b6c788aa6':
        raise ValueError('unexpected head-only firmware')
    actual=read(base/'model-result.json')
    for arm,v in report.items():
        if abs(v['median_e2e_delivered_tok_s']-actual['arms'][arm]['median_tps'])>1e-8:
            raise ValueError('independent result disagrees with operator')
    return {'scope':'Output-head acceleration. There is no FFN in this image.',
            'runs_sha256':digest(model/'runs.jsonl'),'oracle_matches':22,'arms':report,
            'paired_pl_vs':ratios,'timed_output_head':counters,'firmware_sha256':manifest['bitstream_sha256']}

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--head',type=Path,help='path to sanitized historical or fresh KHH1 arm')
    args=parser.parse_args()
    print(json.dumps(read_head(args.head or HIST,check_reference()),indent=2))
