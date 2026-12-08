"""Verify released numerical, transaction and cycle receipts without access to model weights."""
import json
from pathlib import Path
import sys

e=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent/'evidence'
j=json.loads((e/'receipt.json').read_text())
assert len(j['runs'])==6 and len(j['negatives'])==2
for r in j['runs']:
    p=r['pair'];mode=r['mode'];mult=2-p
    assert r['elapsed']==(r['retire0'] if p else r['retire1'])-r['issue0']
    assert (r['aw'],r['w'],r['b'])==(20,320,20)
    ext=sum(port['r'] for port in r['ports'])
    assert sum(port['activation_r'] for port in r['ports'])==86
    assert (ext-86)*16==mult*3*1392640
    assert sorted((x['phase'],x['port'],x['r'],x['ar']) for x in r['phases'])==[
        (s,h,mult*21760,mult*1360) for s in range(3) for h in range(4)]
    assert all(x['peak']==8 for x in r['ports'])
    assert (r['hp2_blocked_clocks']>0)==(mode==2)
    for z in r['stages']:
        assert z['gate_first']<z['gate_last']<z['up_first']<z['up_last']<z['hidden_first']<z['hidden_last']<z['down_first']<z['down_last']<z['first_visible']<=z['last_visible']<z['last_b']<z['head_retired']
    assert r['stages'][0]['last_visible']<r['stages'][1]['first_visible']
    assert r['stages'][1]['head_retired']+(23 if mode else 0)==(r['retire0'] if p else r['retire1'])
    assert (e/f'pair{p}-mode{mode}.log').read_text().count('TRAFFIC ')==12
c=j['each_run_comparisons']
assert (c['gate_fp32'],c['up_fp32'],c['geglu_product_fp32_table_model'],c['post_geglu_q8_bytes'],c['down_trace_fp32'],c['down_external_fp32'])==(4096,4096,4096,4352,1280,1280)
assert all(n['exit']!=0 for n in j['negatives'])
print('PASS 6 timed fused op17 runs, 72 phase/port counts, native output and delayed-retire scope')
