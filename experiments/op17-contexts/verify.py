"""Cross-check the three four-lane runs and their measurement boundary against both controls."""
import hashlib
import json
from pathlib import Path

here=Path(__file__).resolve().parent
shared=here.parent/'op17-pair'
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def check(test, why):
    if not test: raise ValueError(why)
evidence=here/'evidence'
control_path=shared/'evidence/receipt.json'
check(sha(control_path)=='1e9caad960f24451964832c05d9abdd243579f54417815503bdddfa2050f1b09','eight-lane control drift')
check(sha(evidence/'receipt.json')=='3ded68cd32b424ff474ea424c03252e21116376f145095d7c88f16ad7d822cae','tagged receipt drift')
tagged=json.loads((evidence/'receipt.json').read_text())
control=json.loads(control_path.read_text())
check(tagged['binding']['fixture_sha256']==control['binding']['fixture_sha256'],'stimulus differs')
check(all(sha(shared/n)==v for n,v in tagged['fixture_and_scoreboard_sha256'].items()),'scoreboard drift')
check(sha(here.parent/'op16-contexts/op16_context_dot.sv')==tagged['tagged_dot_sha256'],'tagged arithmetic drift')
check(len(tagged['runs'])==3 and len(tagged['negatives'])==2,'coverage')
for r in tagged['runs']:
    mode=r['mode']; s0,s1=r['stages']
    comparisons=[x for x in control['runs'] if x['mode']==mode]
    check(len(comparisons)==2,'matched controls')
    for c in comparisons:
        for n in ('aw','w','b','issue0'): check(r[n]==c[n],n)
        if c['pair']: check(r['phases']==c['phases'],'matched matrix traffic')
    check(sum(p['r'] for p in r['ports'])*16==4179296 and sum(p['activation_r'] for p in r['ports'])==86,'physical reads')
    check(all(p['peak']==8 for p in r['ports']),'read overlap')
    check(r['hp2_blocked_clocks']>0 if mode==2 else r['hp2_blocked_clocks']==0,'HP2 mode')
    check(s0['last_visible']<s0['last_b']<s0['head_retired']<s1['first_visible'] and
          s1['last_visible']<s1['last_b']<s1['head_retired'],'fence order')
    check(s1['head_retired']+(23 if mode else 0)==r['retire0'] and r['elapsed']==r['retire0']-r['issue0'],'retirement hold')
    log=(evidence/f'mode{mode}.log').read_text()
    check(log.count('TRAFFIC ')==12 and log.count('STAGE ')==2,'missing evidence')
    print(mode, 'serial, eight lanes, four lanes', comparisons[0]['elapsed'],comparisons[1]['elapsed'],r['elapsed'])
