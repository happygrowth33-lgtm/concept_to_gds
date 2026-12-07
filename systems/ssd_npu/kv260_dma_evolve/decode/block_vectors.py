import base64,json,random,struct
from pathlib import Path
root=next(d for d in Path(__file__).resolve().parents if (d/'build/kv260-gemma-board/build/local/model.gguf').is_file())
src=root/'build/kv260-certified-head/experiments/certified-head'
cap=json.loads((src/'q8-cases.json').read_text());calls=json.loads((src/'measured.json').read_text())['calls']
rng=random.Random(0x4b4835)
with Path('vectors.txt').open('w') as out,(root/'build/kv260-gemma-board/build/local/model.gguf').open('rb') as gg:
    def emit(w,a):
        hi=sum((v//8 & 31)<<(5*i) for i,v in enumerate(w))
        low=sum((v//8*8)*x for v,x in zip(w,a))
        neg=7*sum(min(0,x) for x in a); pos=7*sum(max(0,x) for x in a)
        exact=sum(v*x for v,x in zip(w,a))
        assert low+neg<=exact<=low+pos
        aq=int.from_bytes(bytes(x&255 for x in a),'little')
        print(f'{hi:040x} {aq:064x} {neg} {pos} {low+neg} {low+pos}',file=out)
    for x in (-128,-1,0,1,127):
        for y in (-128,-1,0,7,127):
            emit([x]*32,[y]*32)
    for ac,meta in zip(cap,calls,strict=True):
        aq=struct.unpack('640b',base64.b64decode(ac['q8']))
        ids=[x[0] for x in meta['q40_top2']]+rng.sample(range(262144),6)
        for row in ids:
            gg.seek(6527680+680*row)
            for k in range(20):
                _,*w=struct.unpack('<H32b',gg.read(34))
                emit(w,aq[32*k:32*k+32])
