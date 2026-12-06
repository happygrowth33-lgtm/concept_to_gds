"""Reproduce the Q40 certificate from the pinned GGUF and small published Q8 activations."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
from adversarial import arm_scores
from replay import Q8, VOCAB, BLOCKS, MODEL_HASH, Winner, q40_bounds, uniform_radius, verify_file

here = Path(__file__).resolve().parent
model = Path(sys.argv[1])
verify_file(model,MODEL_HASH)
w = np.memmap(model,Q8,mode='r',offset=6527680,shape=(VOCAB,BLOCKS))
data=json.loads((here/'measured.json').read_text())
cases=json.loads((here/'q8-cases.json').read_text())
max_scales=np.abs(w['scale'].astype(np.float32)).max(axis=0)
assert np.array_equal(max_scales.astype('<f2').view('<u2'),data['weight_maxima_f16_bits'])
assert len(cases)==len(data['calls'])==32
for case,row in zip(cases,data['calls']):
    assert (case['prompt'],case['step'])==(row['prompt'],row['step'])
    dx=np.array(row['activation_scales_f16_bits'],dtype='<u2').view('<f2')
    q=np.frombuffer(base64.b64decode(case['q8']),dtype='i1').astype(np.int16).reshape(20,32)
    r=uniform_radius(max_scales,dx)
    assert r==row['q40_radius']
    reducer=Winner()
    digest=hashlib.sha256()
    for start in range(0,VOCAB,8192):
        part=w[start:start+8192]
        arm=arm_scores(part,dx,q)
        digest.update(arm.astype('<f4',copy=False).tobytes())
        bounds=q40_bounds(part,dx,q,r)
        exact=arm.astype(np.float64)*(1<<40)
        assert np.all((bounds[0]<=exact)&(exact<=bounds[1]))
        reducer.consume(start,len(part),bounds)
    assert digest.hexdigest()==case['fp32_logits_sha256']
    winner,gap=reducer.decision(VOCAB)
    assert winner==row['token'] and gap==row['q40_low_minus_rival_high']
    assert [[-j,u-r] for u,j in reducer.uppers]==row['q40_top2']
print('PASS authenticated logits digests and Q40 certificates for all 32 complete head invocations')
