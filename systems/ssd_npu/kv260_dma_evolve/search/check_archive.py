"""Check the released lineage, certificate data and score from a clean checkout without a provider."""
import csv
import json
from pathlib import Path
import tempfile
import shutil

from run import verify_result,START,LIMIT,FILES,read,sha

here=Path(__file__).resolve().parent
history=here/'history'; engine=here.parent/'decode'; proto=read(here/'protocol.json')
assert all(sha(engine/f)==proto['evaluator_sha256'][f] for f in FILES)
parent=START
for i in range(1,LIMIT+1):
    g=history/f'g{i:02}';d=read(g/'decision.json');c=d['candidate']
    assert d['parent']==parent and sum(c[k]!=parent[k] for k in parent)==1
    for label,config in [('parent',parent),('child',c)]:
        vals=verify_result(g/label/'result.json',engine,config,'short')
        assert vals==d['parent_metrics' if label=='parent' else 'candidate_metrics']
    improved=d['candidate_metrics']['ideal_cycles_mean']<d['parent_metrics']['ideal_cycles_mean']
    parent=c if improved else parent
    assert d['selected']==parent and d['physical_champion_changed'] is False
end=read(history/'complete.json');assert end['selected_offline']==parent
for label,config in [('parent',START),('selected',parent)]:
    assert verify_result(history/f'confirmation-{label}'/'result.json',engine,config,'storage')==end[f'confirmation_{label}']
controls=[]
with tempfile.TemporaryDirectory() as tmp:
    test=Path(tmp)/'copy';shutil.copytree(history/'g01/child',test)
    org=read(test/'result.json');c=read(history/'g01/decision.json')['candidate']
    for field in ('first_q40','second','certified','ideal_dual_port_cycles','scan_coverage'):
        result=json.loads(json.dumps(org))
        result['records'][0][field]+=1
        with (test/'cases.csv').open('w') as f:
            w=csv.DictWriter(f,fieldnames=result['records'][0].keys());w.writeheader();w.writerows(result['records'])
        result['raw_sha256']=sha(test/'cases.csv')
        (test/'result.json').write_text(json.dumps(result))
        try:verify_result(test/'result.json',engine,c,'short')
        except ValueError:controls.append(field)
        else:raise AssertionError('undetected corruption '+field)
print(json.dumps(dict(generations=LIMIT,rechecked_parent_child_cases=LIMIT*2*16,
                      confirmation_cases=32,rejected_corruptions=controls),indent=2))
