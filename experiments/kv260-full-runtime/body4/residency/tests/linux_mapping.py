"""Exercise Linux AF_ALG and /proc/self/maps identity with one captured B1 request."""
import ctypes as c, json, os, struct, sys
from pathlib import Path
model,manifest,index,trace,dso=map(Path,sys.argv[1:])
lib=c.CDLL(str(dso.resolve()),use_errno=True)
assert lib.fc_prj4_prepare()==0,c.get_errno()
clib=c.CDLL(None);clib.mmap.restype=c.c_void_p
with model.open('rb') as f:
    size=f.seek(0,2);base=clib.mmap(None,c.c_size_t(size),1,2,f.fileno(),0)
    assert base not in (None,c.c_void_p(-1).value)
    j=next(j for j in json.loads(index.read_text())['jobs'] if j['phase']=='decode')
    t=next(t for t in json.loads(manifest.read_text())['tensors'] if t['name']==j['tensor'])
    a=trace.read_bytes()[j['input_offset']:j['input_offset']+j['input_bytes']]
    act=c.create_string_buffer(a);result=(c.c_int64*j['rows'])();stats=c.create_string_buffer(64)
    lib.fc_submit_body4.argtypes=[c.c_char_p,c.c_void_p,c.c_void_p,c.c_uint,c.c_uint,c.c_uint,c.c_void_p,c.c_void_p]
    assert lib.fc_submit_body4(b'join_next_FC_DMA',base+t['source_offset'],act,j['K']//32,j['rows'],1,result,stats)==0,c.get_errno()
    assert lib.qa_reads()==1
    clib.munmap(c.c_void_p(base),c.c_size_t(size))
    print(json.dumps(dict(test='linux_readonly_file_mapping',tensor=t['name'],rows=j['rows'],first_q40=result[0],physical=False)))
