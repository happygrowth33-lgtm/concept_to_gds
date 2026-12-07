"""Build fixed resident input files and a receipt; allocate mutable state in driver only."""
import argparse,hashlib,importlib.util,json
from pathlib import Path
here=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('native_tables',here.parent/'tables/verify.py')
tab=importlib.util.module_from_spec(spec); spec.loader.exec_module(tab)
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def make(segments,board,out):
    out.mkdir(parents=True,exist_ok=True);m=json.loads((here.parent/'manifest.json').read_text());t={v['name']:v for v in m['tensors']}
    byname={v['name']:v for v in m['segments']}; arenas=[];size=[106536960,223744,178257920,90112,108527616,4194304,75202560]
    def add(id,name,path=None,expected=None):
        rec=dict(id=id,name=name,bytes=size[id-1],access='read_only' if path else 'device_state')
        if path:
            if path.stat().st_size!=size[id-1]:raise ValueError('wrong size '+name)
            sha=digest(path)
            if expected and sha!=expected:raise ValueError('payload hash mismatch '+name)
            rec.update(source=str(path.resolve()),sha256=sha)
        arenas.append(rec)
    for i,n in enumerate(('projections','vectors','head'),1):add(i,n,segments/(n+'.bin'),byname[n]['sha256'])
    add(4,'scratch');add(5,'cache')
    tables,receipt=tab.verified(board)
    rope=out/'rope.bin';rope.write_bytes(tables['rope_local']+tables['rope_global'])
    add(6,'rope',rope)
    path=out/'fused.bin'
    with path.open('wb') as f,(segments/'projections.bin').open('rb') as p:
        for layer in range(18):
            for role in ('gate','up','down'):
                w=t[f'blk.{layer}.ffn_{role}.weight']
                if w['length']!=1392640:raise ValueError('bad FFN shape')
                p.seek(w['offset']);v=p.read(w['length'])
                if hashlib.sha256(v).hexdigest()!=w['sha256']:raise ValueError('bad source FFN')
                f.write(v)
    add(7,'fused',path)
    outdoc=dict(model_sha256=m['model_sha256'],arenas=arenas,reserved_total_bytes=sum(size),lookup_receipt=receipt,gelu_residency='GELU ROM must match qualified image; no programmable GELU arena')
    (out/'arenas.json').write_text(json.dumps(outdoc,indent=2)+'\n')
    public={**outdoc,'arenas':[{k:v for k,v in a.items() if k!='source'} for a in arenas]}
    return public
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('segments',type=Path);p.add_argument('board',type=Path);p.add_argument('out',type=Path);a=p.parse_args();print(json.dumps(make(a.segments,a.board,a.out),indent=2))
