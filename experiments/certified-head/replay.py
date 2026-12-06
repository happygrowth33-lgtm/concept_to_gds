"""Certified Q32 head replay. Requires numpy and the hash-pinned model and captures."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

import numpy as np

VOCAB, BLOCKS, WIDTH = 262144, 20, 32
UNIT = 1 << 32
MAX_SCALE = 2 ** -6
Q8 = np.dtype([('scale', '<f2'), ('q', 'i1', (WIDTH,))])
MODEL_HASH = 'e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881'
CAPTURE_HASHES = {
    'short.bin': 'c12a89070bbcacf6588169fbe5ab3a5426828d8bf07df08609b3eaa085f83291',
    'storage.bin': '0117f1d27d6d0b88914bfa26c904153acdd964c71216b9442d022f6a776219f2',
    'short.json': 'ecd65e9df9c25f0f5311dca4797cca5bd1bae47008d205e58584f03af0c5a179',
    'storage.json': '06704ab9e9aba2290e2dd606cd20d3fc2f4df8891605dc2d58da47738d0850db',
}

def verify_file(path, expected):
    digest = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError(f'hash mismatch for {path.name}')

def heads(path):
    with path.open('rb') as fh:
        while (header := fh.read(84)):
            name, graph, k, columns, rows, outputs = struct.unpack('<64s5i', header)
            if name.rstrip(b'\0') != b'token_embd.weight':
                fh.seek(4 * (k*columns + rows*outputs), 1)
                continue
            assert (k, rows, columns, outputs) == (640, VOCAB, 1, 1)
            x = np.frombuffer(fh.read(4*k), dtype='<f4')
            logits = np.frombuffer(fh.read(4*rows), dtype='<f4')
            yield graph, x, logits

def quantize(x):
    x = x.reshape(BLOCKS, WIDTH)
    d32 = np.abs(x).max(axis=1) / np.float32(127)
    inverse = np.divide(np.float32(1), d32, out=np.zeros_like(d32), where=d32!=0)
    q = np.rint(x * inverse[:, None]).astype(np.int16)
    assert np.all((-128<=q) & (q<=127))
    return d32.astype(np.float16), q

def intervals(weights, activation_scale, activation_q):
    """Models exact integer FPGA operations using binary64 only for exact half products."""
    s = weights['scale'].astype(np.float64) * activation_scale.astype(np.float64)
    if not np.all(np.isfinite(s) & (np.abs(s)<=MAX_SCALE)):
        return None
    t = np.rint(s * UNIT).astype(np.int64)
    dots = np.einsum('rbi,bi->rb',weights['q'],activation_q,dtype=np.int32,casting='safe')
    p = np.sum(dots * t,axis=1,dtype=np.int64)
    a = np.sum(np.abs(t),axis=1,dtype=np.int64)
    e = 5242880 + ((a+11)//2)
    return p-e, p+e

def q40_bounds(weights, activation_scale, activation_q, radius):
    """One floor (arithmetic right shift) per exact scaled block dot, as a Q40 example."""
    scales = weights['scale'].astype(np.float64) * activation_scale.astype(np.float64)
    if not np.all(np.isfinite(scales) & (np.abs(scales)<=MAX_SCALE)):
        return None
    dots = np.einsum('rbi,bi->rb',weights['q'],activation_q,dtype=np.int32,casting='safe')
    # Exact before truncation: <=22 significant bits in scales and <=20 in dots.
    terms = np.floor((scales * (1<<40)) * dots).astype(np.int64)
    scores = terms.sum(axis=1,dtype=np.int64)
    return scores-radius, scores+radius

def uniform_radius(max_weight_scale, dx):
    products = max_weight_scale.astype(np.float64) * np.abs(dx.astype(np.float64))
    if not np.all(np.isfinite(products) & (products<=MAX_SCALE)):
        return None
    # The half products are multiples of 2^-48 and sum below 1, so binary64 is exact.
    return int(np.ceil(products.sum() * (1<<39))) + BLOCKS

class Winner:
    """Merge contiguous row groups, retaining one lower and two distinct upper endpoints."""
    def __init__(self):
        self.best_lower = None
        self.uppers = []
        self.count = 0
        self.invalid = False

    def consume(self, first, count, bounds):
        if first != self.count or not count:
            self.invalid = True
        self.count += count
        if bounds is None:
            self.invalid = True
            return
        lower, upper = bounds
        if len(lower)!=count or len(upper)!=count:
            self.invalid = True
            return
        i = int(np.argmax(lower))
        new_lower = (int(lower[i]), -(i+first))
        self.best_lower = new_lower if self.best_lower is None else max(self.best_lower,new_lower)
        top = np.argpartition(upper, -2)[-2:] if count>1 else [0]
        pairs = self.uppers + [(int(upper[j]), -(int(j)+first)) for j in top]
        self.uppers = sorted(pairs, reverse=True)[:2]

    def decision(self, expected):
        if self.invalid or self.count != expected or self.best_lower is None or expected<2:
            return None,None
        lower, neg_id = self.best_lower
        rival = max(u for u,j in self.uppers if j != neg_id)
        margin = lower-rival
        return (-neg_id if margin>0 else None),margin

def run(model, captures):
    verify_file(model,MODEL_HASH)
    for name,digest in CAPTURE_HASHES.items():
        verify_file(captures/name,digest)
    # token_embd.weight data byte offset in the exact GGUF identified above.
    weights = np.memmap(model,Q8, mode='r',offset=6527680,shape=(VOCAB,BLOCKS))
    max_scale = np.abs(weights['scale'].astype(np.float32)).max(axis=0)
    records=[]
    maxima_bits=max_scale.astype(np.float16).view(np.uint16).astype(int).tolist()
    for prompt in ('short','storage'):
        ids=json.loads((captures/f'{prompt}.json').read_text())['output_ids']
        for i,(graph,x,oracle) in enumerate(heads(captures/f'{prompt}.bin')):
            assert np.all(np.isfinite(oracle))
            dx,xq=quantize(x)
            reducer=Winner()
            alt=Winner()
            radius=uniform_radius(max_scale,dx)
            contained=0
            alt_contained=0
            max_delta=0.0
            for first in range(0,VOCAB,8192):
                block=weights[first:first+8192]
                bounds=intervals(block,dx,xq)
                reducer.consume(first,len(block),bounds)
                qb = q40_bounds(block,dx,xq,radius) if radius is not None else None
                alt.consume(first,len(block),qb)
                if qb is not None:
                    target = oracle[first:first+len(block)].astype(np.float64)*(1<<40)
                    alt_contained += int(((qb[0]<=target)&(target<=qb[1])).sum())
                if bounds is None:
                    continue
                lo,hi=bounds
                gold=oracle[first:first+len(block)].astype(np.float64)*UNIT
                contained+=int(((lo<=gold)&(gold<=hi)).sum())
                max_delta=max(max_delta,float(np.max(np.abs((lo+hi)*0.5-gold)))/UNIT)
            cert,gap=reducer.decision(VOCAB)
            alt_id,alt_gap = alt.decision(VOCAB)
            oracle_id = int(np.argmax(oracle))
            selected = oracle_id if cert is None else cert
            assert contained==VOCAB and selected==oracle_id==ids[i]
            assert alt_contained==VOCAB and (alt_id is None or alt_id==oracle_id)
            records.append(dict(prompt=prompt,step=i,graph=graph,contained=contained,token=selected,
                                certified=cert is not None,gap_q32=gap,max_center_error=max_delta,
                                q40_certified=alt_id is not None,q40_contained=alt_contained,
                                q40_low_minus_rival_high=alt_gap,q40_radius=radius,
                                activation_scales_f16_bits=dx.view(np.uint16).astype(int).tolist(),
                                q40_top2=[[int(-j),int(u-radius)] for u,j in alt.uppers]))
        assert i+1==len(ids)==16
    return {'model_sha256':MODEL_HASH,'captures_sha256':CAPTURE_HASHES,'rows_per_token':VOCAB,
            'weight_maxima_f16_bits':maxima_bits,'total_rows':len(records)*VOCAB,'certified_tokens':sum(r['certified'] for r in records),
            'q40_certified_tokens':sum(r['q40_certified'] for r in records),
            'q40_min_gap':min(r['q40_low_minus_rival_high'] for r in records)/(1<<40),
            'min_certified_gap':min(r['gap_q32'] for r in records)/UNIT,'calls':records}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('model',type=Path); p.add_argument('captures',type=Path); p.add_argument('output',type=Path)
    a=p.parse_args()
    result=run(a.model,a.captures)
    a.output.write_text(json.dumps(result,indent=2)+'\n')
    print({k:v for k,v in result.items() if k not in ('calls','captures_sha256')})
