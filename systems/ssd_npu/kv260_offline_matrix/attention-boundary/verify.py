"""Replay captured native Gemma attention and isolate query conversion and rounding."""
import hashlib
import json
import struct
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TOL = 1e-5

def load(path):
    records = {}
    with path.open("rb") as f:
        while name := f.read(32):
            graph, dtype, a, b, c = struct.unpack("<5i", f.read(20))
            arr = np.frombuffer(f.read(4*a*b*c), dtype="<f4").reshape(c,b,a)
            records.setdefault(graph,{})[name.rstrip(b"\0").decode()] = (dtype,arr)
    return records

def cast16(a):
    return a.astype(np.float16).astype(np.float32)

def round_scaled_dot(value):
    # The integer unit is 2^-48 for the product of two binary16 values.
    # Discard excess significand bits with ties-to-even before converting.
    n=abs(value)
    shift=max(0,n.bit_length()-24)
    if shift:
        small=n & ((1<<shift)-1)
        n >>= shift
        mid=1<<(shift-1)
        n += small>mid or (small==mid and n%2==1)
    # Four further binary places apply Gemma's exact 1/16 score scale.
    return np.float32(np.ldexp(float(-n if value<0 else n),shift-52))

def exact_scores(q,k):
    qint=np.ldexp(cast16(q).astype(np.float64),24).astype(np.int64).astype(object)
    kint=np.ldexp(k.astype(np.float64),24).astype(np.int64).astype(object)
    dots=qint@kint.T
    return np.array([[round_scaled_dot(dot) for dot in row] for row in dots],dtype=np.float32)

def dense64(scores, v):
    exp=np.exp(scores.astype(np.float64)-scores.max(axis=1,keepdims=True))
    return (exp/exp.sum(axis=1,keepdims=True))@v.astype(np.float64)

def online(scores,v,tile):
    heads=scores.shape[0]
    maxima=np.full(heads,-np.inf,dtype=np.float32)
    sums=np.zeros(heads,dtype=np.float32)
    weighted=np.zeros((heads,256),dtype=np.float32)
    for p in range(0,len(v),tile):
        s=scores[:,p:p+tile]
        updated=np.maximum(maxima,s.max(axis=1))
        alpha=np.exp(maxima-updated)
        sums*=alpha
        weighted*=alpha[:,None]
        probability=np.exp(s-updated[:,None])
        for probability_at_t,value in zip(probability.T,v[p:p+tile]):
            sums+=probability_at_t
            weighted+=probability_at_t[:,None]*value
        maxima=updated
    return weighted/sums[:,None]

def metrics(delta):
    a=np.abs(np.concatenate([d.ravel() for d in delta]))
    assert np.all(np.isfinite(a))
    return {"values":len(a),"max_abs":float(a.max()),"rms":float(np.sqrt(np.mean(a*a))),
            "abs_above_1e-5":int((a>TOL).sum())}

def evaluate(name, records, name_tokens, overall):
    graphs=[]
    prior_k=np.empty((0,256),dtype=np.float32)
    prior_v=np.empty((0,256),dtype=np.float32)
    for g,t in sorted(records.items()):
        def get(key,dtype):
            kind,x=t[key]
            assert kind==dtype
            return x
        q=get("Qcur-0",0)
        k=get("cache_k",1)[0]
        v=get("cache_v",1)[0]
        raw_k=get("Kcur-0",0)[:,0]
        native=get("native_output",0).astype(np.float64)
        mask=get("mask",1)[0]
        scaled=get("query_scaled",0).transpose(1,0,2)
        pos=get("positions",26).ravel().astype(int)
        assert np.array_equal(pos,np.arange(len(prior_k),len(k)))
        assert q.shape==native.shape==(len(pos),4,256)
        assert len(pos)==(len(name_tokens["prompt_ids"]) if g==0 else 1)
        assert np.array_equal(q*np.float32(0.0625),scaled)
        assert np.array_equal(k[:len(prior_k)],prior_k) and np.array_equal(v[:len(prior_v)],prior_v)
        assert np.array_equal(k[len(prior_k):],cast16(raw_k))
        assert np.all(np.isfinite(q)) and np.array_equal(k,cast16(k)) and np.array_equal(v,cast16(v))
        if g==0:
            assert np.array_equal(native[0],np.repeat(v[0:1].astype(np.float64),4,axis=0))
        if g==1:
            # Flat producer layout accepted by the separate QK testbench generator.
            q[0].astype("<f4").tofile(HERE/(name+"-decode-q.f32"))
            k.astype("<f4").tofile(HERE/(name+"-decode-k.f32"))
        prior_k,prior_v=k,v
        err={}
        def add(label,a,b):
            delta=a.astype(np.float64)-b.astype(np.float64)
            err.setdefault(label,[]).append(delta)
            overall.setdefault(label,[]).append(delta)
        for j,index in enumerate(pos):
            allowed=np.arange(len(k))<=index
            assert np.array_equal(mask[j],np.where(allowed,0.,-np.inf))
            qq=q[j]
            kk=k[allowed]
            vv=v[allowed]
            full_scores=(qq.astype(np.float64)@kk.astype(np.float64).T)/16.
            half_scores=(cast16(qq).astype(np.float64)@kk.astype(np.float64).T)/16.
            # Dense binary64 below is a reference. The datapath model uses
            # Python arbitrary-precision integer products with independent RNE.
            scores=exact_scores(qq,kk)
            reference=dense64(full_scores,vv)
            half_reference=dense64(half_scores,vv)
            reference_same_scores=dense64(scores,vv)
            output=online(scores,vv,32)
            add("q_rounding_logit",half_scores,full_scores)
            add("q_rounding_output",half_reference,reference)
            add("score_rne_and_online_vs_dense_same_fp16_query",output,half_reference)
            add("online_vs_dense_same_rounded_scores",output,reference_same_scores)
            add("candidate_vs_fp32_query_gold",output,reference)
            add("candidate_vs_native_cpu",output,native[j])
            add("native_cpu_vs_fp32_query_gold",native[j],reference)
            add("tile8_vs_tile32",online(scores,vv,8),output)
        graphs.append({"phase":"prefill" if g==0 else "decode","positions":pos.tolist(),
                       "query_heads_per_position":4,"cache_tokens":len(k),
                       "post_rope_q_minmax":[float(q.min()),float(q.max())],
                       "post_rope_k_minmax":[float(raw_k.min()),float(raw_k.max())],
                       "scale_order_changed_query_lanes":int(np.count_nonzero(cast16(q)/16.!=cast16(scaled))),
                       "comparison":{key:metrics(d) for key,d in err.items()}})
    return graphs

def main():
    all_errors={}
    report={"tolerance_abs":TOL,"tile":32,"prompts":{}}
    for name in ("short","storage"):
        path=HERE/(name+".bin")
        tokens=json.loads((HERE/(name+".json")).read_text())
        report["prompts"][name]={"fixture_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                                 "fixture_bytes":path.stat().st_size,**tokens,
                                 "graphs":evaluate(name,load(path),tokens,all_errors)}
    report["aggregate"]={label:metrics(d) for label,d in all_errors.items()}
    (HERE/"results.json").write_text(json.dumps(report,indent=2)+"\n")
    for label,result in report["aggregate"].items():
        print(label,result)
if __name__=="__main__":
    main()
