"""Call production provider through the fifth PRG1 driver, compare all returned signed words."""
import argparse,ctypes as C,json,hashlib
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('lib',type=Path);p.add_argument('vectors',type=Path);a=p.parse_args()
class Stats(C.Structure):
    _fields_=[(f,C.c_uint32) for f in ('flags','cycles','in_bytes','out_bytes','b_responses')]+[(f,C.c_uint64) for f in ('pack_ns','ioctl_ns','return_ns')]
lib=C.CDLL(str(a.lib.resolve()),use_errno=True);fn=lib.fc_submit_projection;fn.argtypes=[C.c_void_p,C.c_void_p,C.c_uint,C.c_uint,C.c_uint,C.c_void_p,C.POINTER(Stats)]
# Keep immutable backing allocations alive; this is also the app's provider lifetime contract.
records=[]
for v in json.loads((a.vectors/'vectors.json').read_text()):
    pay=(a.vectors/v['file']).read_bytes();assert hashlib.sha256(pay).hexdigest()==v['sha256']
    l,r,b=v['blocks'],v['rows'],v['batch'];step=34*l*r;w,x=pay[:step],pay[step:];records.append((w,x))
    out=(C.c_int64*(r*b))();s=Stats()
    rc=fn(w,x,l,r,b,out,C.byref(s)); assert rc==0,(v['name'],C.get_errno())
    assert list(out)==v['golden_q40'] and s.out_bytes==8*r*b and s.in_bytes==((34*l+15)//16)*16*b+((34*l*r+15)//16)*16 and s.cycles and s.b_responses and not s.flags
    print(json.dumps(dict(name=v['name'],blocks=l,rows=r,batch=b,verified=r*b,matched=True,cycles=s.cycles,in_bytes=s.in_bytes,out_bytes=s.out_bytes,b_responses=s.b_responses)),flush=True)
