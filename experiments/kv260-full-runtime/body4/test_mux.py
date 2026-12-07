"""No-device proof that B=1 selects the four-shard leaf and B2..8 the scalar leaf."""
import ctypes as C,os,subprocess,sys
from pathlib import Path
p=Path(sys.argv[1]).resolve(); ext='dylib' if sys.platform=='darwin' else 'so'
for name in ('scalar','four'):
    src='''#include <stdint.h>
int fc_submit_projection(void*w,void*a,unsigned l,unsigned r,unsigned b,int64_t *o,void*s){*o=100+b;return 0;}''' if name=='scalar' else '''#include <stdint.h>
int fc_submit_body4(const char*n,void*w,void*a,unsigned l,unsigned r,unsigned b,int64_t*o,void*s){*o=200+b;return 0;}'''
    source=p/(name+'.c');source.write_text(src)
    subprocess.run(['cc','-dynamiclib' if ext=='dylib' else '-shared','-fPIC',str(source),'-o',str(p/(name+'.'+ext))],check=True)
os.environ['FC_SCALAR_DSO']=str(p/('scalar.'+ext));os.environ['FC_FOUR_DSO']=str(p/('four.'+ext))
fn=C.CDLL(str(p/('libhybrid.'+ext))).fc_submit_projection;fn.argtypes=[C.c_void_p,C.c_void_p,C.c_uint,C.c_uint,C.c_uint,C.c_void_p,C.c_void_p]
buf=C.c_int64();stats=C.create_string_buffer(100)
for b in range(1,9):
    assert fn(None,None,20,8,b,C.byref(buf),stats)==0 and buf.value==(200 if b==1 else 100)+b
assert fn(None,None,20,8,9,C.byref(buf),stats)!=0
print('{"mock_routes_checked":8,"out_of_range_batch_rejected":true}')
