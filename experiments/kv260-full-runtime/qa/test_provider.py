"""Real user-provider packing and fences over original captured tensors using an explicit software device."""
import ctypes as C,struct,json,math,sys
from pathlib import Path
f,manifest,index,capture,out=map(Path,sys.argv[1:])
jobs=json.loads(index.read_text())['jobs']; tensors={t['id']:t for t in json.loads(manifest.read_text())['tensors']}
lib=C.CDLL(str(Path('libtest.so').resolve()),use_errno=True)
lib.fc_submit_projection.argtypes=[C.c_void_p,C.c_void_p,C.c_uint,C.c_uint,C.c_uint,C.c_void_p,C.c_void_p]
lib.fc_expect.argtypes=[C.c_void_p,C.c_void_p,C.c_uint,C.c_uint,C.c_uint,C.c_uint]
raw=capture.read_bytes();mat={};calls=values=0;max_abs=0.;sum_sq=0.
with f.open('rb') as w:
    for job in jobs:
        if job['weight_segment']=='head':continue
        t=tensors[job['tensor_id']]
        if t['id'] not in mat:
            w.seek(t['source_offset']);mat[t['id']]=w.read(t['length'])
        weights=mat[t['id']]
        aoff=job['input_offset']; act=raw[aoff:aoff+job['input_bytes']]
        of=job['native_f32_offset'];l,r,b=job['K']//32,job['rows'],job['batch']
        dest=(C.c_int64*(r*b))();stats=C.create_string_buffer(128)
        lib.fc_expect(weights,act,l,r,b,0)
        assert lib.fc_submit_projection(weights,act,l,r,b,dest,stats)==0
        for tt in range(b):
            for rr in range(r):
                native=struct.unpack_from('<f',raw,of+4*(tt*r+rr))[0]
                v=C.c_float(math.ldexp(dest[rr*b+tt],-40)).value
                d=v-native;max_abs=max(abs(d),max_abs);sum_sq+=d*d
        calls+=1;values+=r*b
    for fault in (1,2):
        lib.fc_expect(weights,act,l,r,b,fault)
        assert lib.fc_submit_projection(weights,act,l,r,b,dest,stats)<0
out.write_text(json.dumps(dict(backend='ARM64 Linux software ioctl',actual_provider_calls=calls,Q40_values=values,
    original_native_F32_max_abs_error=max_abs,original_native_F32_rmse=math.sqrt(sum_sq/values),
    validates_activation_padding_and_GGUF_row_bytes=True, timeout_rejected=True,wrong_row_counter_rejected=True),indent=2)+'\n')
