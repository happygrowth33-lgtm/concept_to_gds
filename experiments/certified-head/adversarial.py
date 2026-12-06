"""Independent literal Arm-order reference and tests for the two certificate examples."""
import numpy as np
from replay import BLOCKS, Q8, UNIT, Winner, intervals, q40_bounds, uniform_radius

def arm_scores(w,dx,xq):
    p=w['q'].astype(np.int16)*xq[None,:,:]
    dots=p.reshape(len(w),20,4,4,2).sum(axis=(2,4),dtype=np.int32)
    scale=w['scale'].astype(np.float32)*dx.astype(np.float32)
    terms=dots.astype(np.float32)*scale[:,:,None]
    accum=np.zeros((2,len(w),4),np.float32)
    for b in range(BLOCKS):
        accum[b%2]+=terms[:,b]
    return np.add.reduce((accum[:,:,0]+accum[:,:,1])+(accum[:,:,2]+accum[:,:,3]),axis=0,dtype=np.float32)

def check(w,dx,xq,expected_cert=None):
    ref=arm_scores(w,dx,xq)
    idx=int(np.argmax(ref))
    r=uniform_radius(np.abs(w['scale'].astype(np.float32)).max(axis=0),dx)
    for bounds,step in ((intervals(w,dx,xq),UNIT),(q40_bounds(w,dx,xq,r) if r is not None else None,1<<40)):
        gate=Winner()
        for j in range(len(w)):
            pair=tuple(a[j:j+1] for a in bounds) if bounds is not None else None
            gate.consume(j,1,pair)
        winner,_=gate.decision(len(w))
        if bounds is not None:
            assert ((bounds[0]<=ref.astype(np.float64)*step)&(ref.astype(np.float64)*step<=bounds[1])).all()
        if expected_cert is not None:
            assert (winner is not None)==expected_cert
        assert winner is None or winner==idx
        fallback=idx if winner is None else winner
        assert fallback==idx

def main():
    w=np.zeros((6,BLOCKS),dtype=Q8)
    dx=np.ones(BLOCKS,dtype=np.float16)*np.float16(0.125)
    xq=np.full((BLOCKS,32),127,dtype=np.int16)
    w['scale']=0.0625
    w['q']=-128
    w['q'][[1,4]]=127
    check(w,dx,xq,False)  # tied nonzero best, earliest id is 1
    w['q'][1]=-128
    check(w,dx,xq,True)   # wide gap and extreme signed values
    w['scale']=0
    check(w,dx,xq,False)  # all equal
    w['scale']=np.float16(2**-24)
    w['q'][:]=0
    w['q'][2,0,0]=1
    dx[:]=np.float16(2**-24)
    xq[:]=1
    check(w,dx,xq,False)  # true winner only 2^-48 ahead; fixed centers tie
    w['scale']=0.25
    dx[:]=0.25
    check(w,dx,xq,False)  # outside finite scale bound, CPU oracle used
    rng=np.random.default_rng(35397)
    for _ in range(60):
        w['scale']=rng.uniform(-0.03,0.03,(6,BLOCKS)).astype(np.float16)
        w['q']=rng.integers(-128,128,(6,BLOCKS,32),dtype=np.int8)
        xq=rng.integers(-128,128,(BLOCKS,32),dtype=np.int16)
        dx=rng.uniform(-0.25,0.25,BLOCKS).astype(np.float16)
        check(w,dx,xq)
    # Ambiguity among five or more rows cannot be fixed by taking four IDs.
    gate=Winner(); gate.consume(0,6,(np.zeros(6,dtype=np.int64),np.ones(6,dtype=np.int64)))
    assert gate.decision(6)[0] is None
    gate=Winner(); gate.consume(1,2,(np.array([5,1]),np.array([5,1])))
    assert gate.decision(2)[0] is None
    gate=Winner(); gate.consume(0,2,(np.array([5,1]),np.array([5,1])))
    assert gate.decision(3)[0] is None
    for value in (np.float16(np.nan),np.float16(np.inf)):
        w['scale'][0,0]=value
        assert intervals(w,dx,xq) is None
        assert uniform_radius(np.abs(w['scale'].astype(np.float32)).max(axis=0),dx) is None
    print('PASS two arithmetic examples: ties, near tie, signed extrema, signed scales, 60 seeded random 6-row heads, incomplete streams, non-finite and range fallback')

if __name__=='__main__':
    main()
