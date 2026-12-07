"""Replay captured activations through the actual provider and kernel handlers."""
import argparse, ctypes as c, os, errno, hashlib, json, mmap, struct, sys
from pathlib import Path

def file_hash(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1<<20),b''):h.update(chunk)
    return h.hexdigest()

def oracle(w,a,blocks):
    acc=0
    for j in range(blocks):
        p=34*j
        sw,*qw=struct.unpack_from('<H32b',w,p)
        sx,*qx=struct.unpack_from('<H32b',a,p)
        def scale(h):
            e=(h>>10)&31
            assert e<31
            m=(h&1023)+(1024 if e else 0)
            return (-m if h&32768 else m),max(1,e)
        mw,ew=scale(sw);mx,ex=scale(sx)
        val=mw*mx*sum(x*y for x,y in zip(qw,qx))
        shift=ew+ex-10
        acc+=val<<shift if shift>=0 else val>>-shift
    return acc

def run(model,manifest,index,trace,source):
    doc=json.loads(manifest.read_text());ts={t['name']:t for t in doc['tensors']}
    jobs=json.loads(index.read_text())['jobs']; raw=trace.read_bytes()
    assert file_hash(model)==doc['model_sha256']
    lib=c.CDLL('./release/libspn_mock.so',use_errno=True)
    if os.environ['MOCK_SPN_MIB']=='64':assert lib.mock_edge_tests()==0
    lib.fc_submit_projection_spn.argtypes=[c.c_char_p,c.c_void_p,c.c_void_p,c.c_uint,c.c_uint,c.c_uint,c.c_void_p,c.c_void_p]
    if source=='gguf':os.environ['FC_SPN_STAGE_GGUF']=str(model)
    if source=='packed':
        packed=Path('test-projections.bin')
        with model.open('rb') as f,packed.open('wb') as out:
            for t in sorted((t for t in ts.values() if t['segment']=='projections'),key=lambda t:t['offset']):
                f.seek(t['source_offset']);out.seek(t['offset']);out.write(f.read(t['length']))
        assert file_hash(packed)==next(s['sha256'] for s in doc['segments'] if s['name']=='projections')
        os.environ['FC_SPN_STAGE_PACKED']=str(packed.resolve())
    p=lib.fc_spn_prepare()
    assert p==0,(p,c.get_errno())
    commands=checks=total_in=total_out=0
    aggregate=hashlib.sha256();tr=c.create_string_buffer(raw)
    with model.open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_COPY) as mm:
        base=c.addressof(c.c_uint8.from_buffer(mm))
        for job in jobs:
            if job['weight_segment']!='projections':continue
            name=job['tensor']; t=ts[name];blocks=job['K']//32;rows=job['rows'];b=job['batch']
            step=34*blocks;ofs=t['source_offset'];aofs=job['input_offset']
            assert hashlib.sha256(raw[aofs:aofs+job['input_bytes']]).hexdigest()==job['input_sha256']
            out=(c.c_int64*(rows*b))();stats=c.create_string_buffer(64)
            args=(name.encode(),base+ofs,c.addressof(tr)+aofs,blocks,rows,b,out,stats)
            assert lib.fc_submit_projection_spn(*args)==0,(name,c.get_errno())
            flags,cycles,inp,output,resp=struct.unpack_from('<5I',stats)
            assert not flags and cycles and inp==((step+15)&~15)*b+((step*rows+15)&~15) and output==8*b*rows and resp
            for r,k in [(0,0),(rows//2,b//2),(rows-1,b-1)]:
                value=oracle(mm[ofs+r*step:ofs+(r+1)*step],raw[aofs+k*step:aofs+(k+1)*step],blocks)
                assert out[r*b+k]==value,(name,r,k)
                checks+=1
            if not commands:
                # Process a failed read on an otherwise valid command and require
                # the provider to leave the original caller destination untouched.
                out[0]=123
                lib.mock_short_read(1)
                assert lib.fc_submit_projection_spn(*args)==-1 and c.get_errno()==errno.EPROTO and out[0]==123
                lib.mock_short_read(0)
                assert lib.fc_submit_projection_spn(*args)==0
                wrong=c.create_string_buffer(step*rows)
                assert lib.fc_submit_projection_spn(args[0],c.addressof(wrong),*args[2:])==-1 and c.get_errno()==errno.EBADMSG
            aggregate.update(bytes(out));total_in+=inp;total_out+=output;commands+=1
    assert commands==252
    lib.fc_spn_reset()
    print(json.dumps(dict(source=source,weight_mib=int(os.environ['MOCK_SPN_MIB']),model_sha256=doc['model_sha256'],
        commands=commands,checked_q40_scores=checks,all_q40_sha256=aggregate.hexdigest(),dma_input_bytes=total_in,
        dma_output_bytes=total_out,physical=False),indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for name in ('model','manifest','index','trace'):p.add_argument(name,type=Path)
    p.add_argument('source',choices=['packed','gguf','demand']);run(**vars(p.parse_args()))
