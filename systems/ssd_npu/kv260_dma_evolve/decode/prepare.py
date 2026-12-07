import base64, hashlib, json, struct
from pathlib import Path

root=next(d for d in Path(__file__).resolve().parents if (d/'build/kv260-gemma-board/build/local/model.gguf').is_file())
model=root/'build/kv260-gemma-board/build/local/model.gguf'
source=root/'build/kv260-certified-head/experiments/certified-head'
calls=json.loads((source/'measured.json').read_text())['calls']
captures=json.loads((source/'q8-cases.json').read_text())
assert len(calls)==len(captures)==32
with model.open('rb') as stream:
    digest=hashlib.file_digest(stream,'sha256').hexdigest()
assert digest=='e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881'
with Path('cases.bin').open('wb') as f:
    for c,a in zip(calls,captures,strict=True):
        assert (c['prompt'],c['step'])==(a['prompt'],a['step']) and c['q40_certified']
        q=base64.b64decode(a['q8'],validate=True)
        for i,s in enumerate(c['activation_scales_f16_bits']):
            f.write(struct.pack('<H',s)+q[32*i:32*i+32])
        for rid,score in c['q40_top2']:
            f.write(struct.pack('<iq',rid,score))
        f.write(struct.pack('<q',c['q40_radius']))
files={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [source/'measured.json',source/'q8-cases.json',Path('cases.bin')]}
Path('inputs.json').write_text(json.dumps({'model_sha256':digest,'tensor_file_offset':6527680,
    'inputs':files,'cases':[[c['prompt'],c['step'],c['token']] for c in calls]},indent=2)+'\n')
