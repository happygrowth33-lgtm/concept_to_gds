"""Pack and verify byte-identical original fixed-model weights, no inferred physical addresses."""
import argparse,hashlib,json,struct,math
from pathlib import Path
MODEL='e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881'
SIZES={0:1,1:1,2:2,3:2,4:4,5:4,6:4,7:1,10:8,11:8,12:8}
def directory(f):
    def read(fmt):return struct.unpack('<'+fmt,f.read(struct.calcsize('<'+fmt)))[0]
    def string():return f.read(read('Q')).decode()
    def skip(t):
        if t==8:f.seek(read('Q'),1)
        elif t==9:
            elem,n=read('I'),read('Q')
            if elem in SIZES:f.seek(SIZES[elem]*n,1)
            else:
                for _ in range(n):skip(elem)
        else:f.seek(SIZES[t],1)
    assert f.read(4)==b'GGUF' and read('I')==3
    n,m=read('Q'),read('Q');align=32
    for _ in range(m):
        k,t=string(),read('I')
        if k=='general.alignment':align=read('I')
        else:skip(t)
    entries=[]
    for _ in range(n):
        name=string();shape=[read('Q') for _ in range(read('I'))];typ,ofs=read('I'),read('Q')
        ne=math.prod(shape)
        if typ==8:assert shape[0]%32==0; size=ne//32*34
        elif typ==0:size=ne*4
        else:raise ValueError((name,typ))
        entries.append(dict(name=name,shape=shape,type='Q8_0' if typ==8 else 'F32',length=size,source_offset=ofs))
    data=(f.tell()+align-1)//align*align
    for t in entries:t['source_offset']+=data
    assert len({t['name'] for t in entries})==n
    return entries
def run(src, dest, manifest):
    with src.open('rb') as f:
        assert hashlib.file_digest(f,'sha256').hexdigest()==MODEL
        f.seek(0); entries=directory(f)
        groups={}
        for i,t in enumerate(sorted(entries,key=lambda t:t['name'])):
            name=t['name']; t['id']=i
            segment='head' if name=='token_embd.weight' else 'projections' if t['type']=='Q8_0' else 'vectors'
            t['segment']=segment;g=groups.setdefault(segment,[])
            ofs=g[-1]['offset']+g[-1]['length'] if g else 0
            t['offset']=(ofs+15)//16*16;g.append(t)
        dest.mkdir(parents=True,exist_ok=True);segments=[]
        for group,tensors in groups.items():
            path=dest/(group+'.bin');tmp=path.with_suffix('.tmp')
            with tmp.open('wb') as w:
                for t in tensors:
                    w.write(bytes(t['offset']-w.tell())); f.seek(t['source_offset'])
                    out=hashlib.sha256(); remaining=t['length']
                    while remaining:
                        b=f.read(min(1<<20,remaining)); assert b
                        w.write(b);out.update(b);remaining-=len(b)
                    t['sha256']=out.hexdigest()
            with tmp.open('rb') as r:
                for t in tensors:
                    r.seek(t['offset']);h=hashlib.sha256();remain=t['length']
                    while remain: b=r.read(min(remain,1<<20));assert b;h.update(b);remain-=len(b)
                    assert h.hexdigest()==t['sha256']
                r.seek(0); digest=hashlib.file_digest(r,'sha256').hexdigest()
            tmp.replace(path);segments.append(dict(name=group,length=path.stat().st_size,sha256=digest))
    doc=dict(model_sha256=MODEL,alignment=16,tensors=sorted(entries,key=lambda t:t['id']),segments=segments,aliases={'output.weight':'token_embd.weight'},physical_base=None)
    assert 'output.weight' not in {t['name'] for t in entries}
    manifest.write_text(json.dumps(doc,indent=2)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('gguf',type=Path);p.add_argument('out',type=Path);p.add_argument('manifest',type=Path)
    a=p.parse_args();run(a.gguf,a.out,a.manifest)
