"""Small fifth-port qualification on exact public Cortex-A53 activations and original GGUF row bytes."""
from pathlib import Path
import argparse,hashlib,json,math,struct
here=Path(__file__).resolve().parent.parent
def q40(w,a):
    acc=0
    for off in range(0,len(w),34):
        d1,=struct.unpack_from('<e',w,off);d2,=struct.unpack_from('<e',a,off)
        xv=struct.unpack_from('32b',a,off+2);wv=struct.unpack_from('32b',w,off+2)
        acc+=math.floor(math.ldexp(d1*d2*sum(x*y for x,y in zip(xv,wv)),40))
    return acc
p=argparse.ArgumentParser();p.add_argument('gguf',type=Path);p.add_argument('index',type=Path);p.add_argument('records',type=Path);p.add_argument('out',type=Path); args=p.parse_args()
m=json.loads((here/'manifest.json').read_text()); weights={x['name']:x for x in m['tensors']}
idx=json.loads(args.index.read_text());raw=args.records.read_bytes()
args.out.mkdir(exist_ok=True,parents=True);entries=[]
with args.gguf.open('rb') as f:
    for name,kind,b in [('query','attn_q',1),('out','attn_output',3),('down','ffn_down',6)]:
        tname=f'blk.0.{kind}.weight';j,=[v for v in idx['jobs'] if v['tensor']==tname and v['graph']==0]
        w=weights[tname];k,rows=w['shape'];stride=k//32*34
        act=raw[j['input_offset']:j['input_offset']+stride*b]
        pp=[0,rows//2,rows-1]; data=b''
        for at in pp:f.seek(w['source_offset']+at*stride);data+=f.read(stride)
        gold=[q40(data[i*stride:(i+1)*stride],act[t*stride:(t+1)*stride]) for i in range(3) for t in range(b)]
        pay=data+act; file=args.out/(name+'.bin');file.write_bytes(pay)
        entries.append(dict(name=name,tensor=tname,original_rows=pp,blocks=k//32,rows=3,batch=b,sha256=hashlib.sha256(pay).hexdigest(),file=file.name,golden_q40=gold))
(args.out/'vectors.json').write_text(json.dumps(entries,indent=2)+'\n')
