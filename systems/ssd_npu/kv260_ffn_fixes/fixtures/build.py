"""Export authentic layer-0 gate/up prefill positions and independent Q40/Arm FP32 oracles."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

import numpy as np

MODEL_HASH = 'e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881'
CAPTURE_HASH = '0117f1d27d6d0b88914bfa26c904153acdd964c71216b9442d022f6a776219f2'
IDS_HASH = '06704ab9e9aba2290e2dd606cd20d3fc2f4df8891605dc2d58da47738d0850db'
PROMPT = 'An SSD controller reads a page of key and value tensors from storage into memory. To compute attention for the next token, the accelerator must'
Q8 = np.dtype([('d','<f2'),('q','i1',32)])
GGUF_DATA = {'blk.0.ffn_gate.weight': 187923648, 'blk.0.ffn_up.weight': 189318848}

def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(4<<20),b''):
            h.update(block)
    return h.hexdigest()

def captured_pair(path):
    arrays={}
    with path.open('rb') as f:
        while header:=f.read(84):
            name,g,k,cols,rows,outcols=struct.unpack('<64s5i',header)
            name=name.rstrip(b'\0').decode()
            if g!=0 or name not in GGUF_DATA:
                f.seek(4*(k*cols+rows*outcols),1)
                continue
            assert (k,cols,rows,outcols)==(640,28,2048,28) and name not in arrays
            x=np.frombuffer(f.read(4*k*cols),dtype='<f4').reshape(cols,k)
            y=np.frombuffer(f.read(4*rows*outcols),dtype='<f4').reshape(outcols,rows)
            arrays[name]=x,y
            if len(arrays)==2:
                break
    assert len(arrays)==2
    gate,up=(arrays[k] for k in GGUF_DATA)
    assert gate[0].tobytes()==up[0].tobytes()
    return gate[0],np.concatenate([gate[1],up[1]],axis=1)

def quantize(x):
    x=x.reshape(28,20,32)
    scales=np.max(np.abs(x),axis=2)/np.float32(127)
    inv=np.divide(np.float32(1),scales,out=np.zeros_like(scales),where=scales!=0)
    codes=np.rint(x*inv[:,:,None])
    assert np.all(np.abs(codes)<=127)
    result=np.empty((28,20),dtype=Q8)
    result['d']=scales.astype('<f2')
    result['q']=codes.astype('i1')
    return result

def mantissa_exponent(d):
    bits=d.view('<u2').astype(np.int64)
    exponent=(bits>>10)&31
    assert np.all(exponent!=31)
    significand=(bits&1023)+np.where(exponent,1024,0)
    return np.where(bits&32768,-significand,significand),np.maximum(exponent,1)-25

def oracle(w,x):
    products=w['q'].astype(np.int16)*x['q'].astype(np.int16)
    dot=products.sum(axis=-1,dtype=np.int64)
    mw,ew=mantissa_exponent(w['d'])
    mx,ex=mantissa_exponent(x['d'])
    scaled=dot*mw*mx
    shift=40+ew+ex
    left=np.maximum(0,shift)
    assert np.all(np.abs(scaled)<=(np.iinfo(np.int64).max>>left))
    terms=(scaled<<left)>>np.maximum(0,-shift)
    assert np.all(np.sum(np.abs(terms.astype(np.float64)),axis=1)<2**62)
    score=terms.sum(axis=1,dtype=np.int64)
    # Additional independent arithmetic check: exact dyadic binary64 products have
    # <=42 significand bits, hence the pre-floor exact Q40 values are representable.
    real=w['d'].astype(np.float64)*x['d'].astype(np.float64)
    alternative=np.floor(np.ldexp(real*dot,40)).astype(np.int64)
    assert np.array_equal(terms,alternative)
    # Separate reproduction of native nonfused Cortex-A53 four-lane float order.
    lane=products.reshape(-1,20,4,4,2).sum(axis=(2,4),dtype=np.int32)
    factor=w['d'].astype(np.float32)*x['d'].astype(np.float32)
    p=lane.astype(np.float32)*factor[:,:,None]
    acc=np.zeros((2,len(w),4),dtype=np.float32)
    for b in range(20):
        acc[b%2]+=p[:,b]
    red=(acc[:,:,0]+acc[:,:,1])+(acc[:,:,2]+acc[:,:,3])
    return score,red[0]+red[1]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ['model','storage_bin','storage_json','output']:
        parser.add_argument(arg,type=Path)
    a=parser.parse_args()
    for path,digest in [(a.model,MODEL_HASH),(a.storage_bin,CAPTURE_HASH),(a.storage_json,IDS_HASH)]:
        if sha(path)!=digest: raise ValueError(f'Unexpected input {path.name}')
    a.output.mkdir(parents=True,exist_ok=True)
    ids=json.loads(a.storage_json.read_text())['prompt_ids']
    assert len(ids)==28
    w=np.concatenate([np.memmap(a.model,Q8,mode='r',offset=off,shape=(2048,20)) for off in GGUF_DATA.values()])
    x,y=captured_pair(a.storage_bin)
    acts=quantize(x)
    golden=[]
    positions=[]
    for i,act in enumerate(acts):
        score,fp=oracle(w,act)
        assert fp.tobytes()==y[i].tobytes()
        golden.append(score)
        positions.append({'position':i,'token_id':ids[i],'sha256_q8':hashlib.sha256(act.tobytes()).hexdigest(),'q40_sha256':hashlib.sha256(score.astype('<i8').tobytes()).hexdigest()})
    assert len({r['sha256_q8'] for r in positions})==28
    files={}
    for name,buf in [('activations.q8',acts),('weights.q8',w),('expected.q40le',np.array(golden,dtype='<i8')),('input.f32le',x),('native.f32le',y)]:
        p=a.output/name
        p.write_bytes(buf.tobytes());files[name]={'sha256':sha(p),'bytes':p.stat().st_size}
    result={'llama_cpp_commit':'5f7e166cbf7b9ca928c7fad990098ef32358ac75','model_sha256':MODEL_HASH,
            'native_capture_sha256':CAPTURE_HASH,'prompt_ids_source_sha256':IDS_HASH,'graph':0,'phase':'prefill','prompt':PROMPT,
            'quantization':'Q8_0, 32 lanes per binary16 scale. codes use FP32 absmax/127, FP32 inverse, round-to-even.',
            'q40':'floor each scaled 32-lane integer dot separately in Q40; sum 20 int64 terms per row.',
            'gguf_weight_tensor_file_offsets':GGUF_DATA,'n_positions':28,'rows_per_projection':2048,
            'native_fp32_bit_matches':int(y.size),'independent_q40_term_matches':int(y.size)*20,'files':files,'positions':positions}
    (a.output/'manifest.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ('n_positions','native_fp32_bit_matches','independent_q40_term_matches','files')},indent=2))

if __name__=='__main__':
    main()
