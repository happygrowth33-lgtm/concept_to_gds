import argparse,hashlib,json,struct
from collections import Counter
from pathlib import Path
here=Path(__file__).resolve().parent
def parse(prefix):
    manifest=json.loads((here/'manifest.json').read_text()); tensors={t['name']:t for t in manifest['tensors']};tensors['output.weight']=tensors['token_embd.weight']
    nodes={}
    for l in prefix.with_suffix('.nodes.tsv').read_text().splitlines():
        graph,seq,op,name,typ,sh,nb,*src=l.split('\t')
        sources=[]
        for field in src:
            ix,sname,st,dim,strides=field.split(':')
            sources.append(dict(slot=int(ix),name=sname,type=st,shape=list(map(int,dim.split(','))),stride=list(map(int,strides.split(',')))))
        nodes[int(seq)]=dict(step=int(seq),graph=int(graph),phase='prefill' if int(graph)==0 else 'decode',op=op,name=name,type=typ,shape=list(map(int,sh.split(','))),stride=list(map(int,nb.split(','))),sources=sources)
    jobs=[]
    with prefix.with_suffix('.proj.bin').open('rb') as f:
        while h:=f.read(20):
            graph,seq,k,r,b=struct.unpack('<5I',h);node=nodes[seq]; t=tensors[node['sources'][0]['name']]
            assert [k,r]==t['shape'] and node['graph']==graph
            off=f.tell();act=f.read(34*k//32*b); ori=f.tell();gold=f.read(4*r*b)
            assert len(gold)==4*r*b
            jobs.append(dict(graph=graph,step=seq,phase=node['phase'],tensor=t['name'],tensor_id=t['id'],K=k,rows=r,batch=b,input_offset=off,input_bytes=len(act),input_sha256=hashlib.sha256(act).hexdigest(),
              native_f32_offset=ori,native_f32_bytes=len(gold),native_f32_sha256=hashlib.sha256(gold).hexdigest(),weight_segment=t['segment'],weight_offset=t['offset'],weight_bytes=t['length']))
    assert len(jobs)==254
    for g in [0,1]:
        names={j['tensor'] for j in jobs if j['graph']==g}
        assert len(names)==127 and names.issuperset(t['name'] for t in tensors.values() if t['type']=='Q8_0')
    index=dict(schema='gemma-fullruntime-projections-v1',model_sha256=manifest['model_sha256'],binary_name=prefix.with_suffix('.proj.bin').name,
        record_layout='LE graph/step/K/rows/batch u32, raw Q8_0 token-major activations, native FP32 token-major outputs; offsets absolute',jobs=jobs)
    prefix.with_suffix('.index.json').write_text(json.dumps(index,indent=2)+'\n')
    prefix.with_suffix('.graph.json').write_text(json.dumps(list(nodes.values()),separators=(',',':'))+'\n')
    print(json.dumps(dict(graphs=2,nodes=len(nodes),projections=len(jobs),per_phase={g:dict(Counter(n['op'] for n in nodes.values() if n['graph']==g)) for g in (0,1)}),indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('prefix',type=Path);parse(p.parse_args().prefix)
