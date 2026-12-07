"""Independent GGUF byte geometry. No runtime, driver parser or generated operator manifest."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import struct

EXPECTED_MODEL="e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
ROLES={"attn_q":(640,1024),"attn_k":(640,256),"attn_v":(640,256),"attn_output":(1024,640),
       "ffn_gate":(640,2048),"ffn_up":(640,2048),"ffn_down":(2048,640)}


def aligned(value,quantum=16):
    return ((value+quantum-1)//quantum)*quantum


def directory(f):
    def num(fmt):
        sz=struct.calcsize("<"+fmt)
        return struct.unpack("<"+fmt,f.read(sz))[0]
    def string():
        return f.read(num("Q")).decode()
    def skip(kind):
        if kind==8:
            f.seek(num("Q"),1)
        elif kind==9:
            item,n=num("I"),num("Q")
            for _ in range(n):skip(item)
        else:
            f.seek((1,1,2,2,4,4,4,1,0,0,8,8,8)[kind],1)
    assert f.read(4)==b"GGUF" and num("I")==3
    nt,nm=num("Q"),num("Q")
    alignment=32
    for _ in range(nm):
        key,kind=string(),num("I")
        if key=="general.alignment":
            assert kind==4
            alignment=num("I")
        else:skip(kind)
    tensors={}
    for _ in range(nt):
        name=string()
        dims=tuple(num("Q") for _ in range(num("I")))
        assert name not in tensors
        tensors[name]=(dims,num("I"),num("Q"))
    return aligned(f.tell(),alignment),tensors


def partition(rows):
    # Assign adjacent pairs to workers using independent integer prefix counts.
    pairs=math.ceil(rows/2)
    lengths=[min(rows,2*(pairs//4+(p < pairs%4))) for p in range(4)]
    cuts=[0]
    for length in lengths:
        cuts.append(min(rows,cuts[-1]+length))
    assert cuts[-1]==rows
    return [(cuts[p],cuts[p+1]-cuts[p]) for p in range(4)]


def layout(model):
    with model.open("rb") as f:
        digest=hashlib.file_digest(f,"sha256").hexdigest()
        assert digest==EXPECTED_MODEL
        f.seek(0);base,tensors=directory(f)
        shards=[]; tails=[0]*4; digests=[hashlib.sha256() for _ in range(4)]
        names=sorted((f"blk.{i}.{role}.weight",i,role) for i in range(18) for role in ROLES)
        for slot,(name,layer,role) in enumerate(names):
            inner,rows=ROLES[role]
            dims,kind,offset=tensors[name]
            assert dims==(inner,rows) and kind==8
            stride=inner//32*34
            f.seek(base+offset); raw=f.read(rows*stride)
            assert len(raw)==rows*stride
            if slot%7==0:
                group_start=tails.copy()
            for port,(first,count) in enumerate(partition(rows)):
                part=raw[first*stride:(first+count)*stride]; pos=tails[port]
                padding=bytes(aligned(len(part))-len(part))
                shards.append(dict(slot=slot,tensor_sha256=hashlib.sha256(raw).hexdigest(),layer=layer,role=role,tensor=name,port=port,first=first,rows=count,
                    q8_blocks=inner//32,row_bytes=stride,gguf_offset=base+offset+first*stride,
                    arena_offset=pos,extent_group=slot//7,extent_offset=pos-group_start[port],shard_bytes=len(part),pad_bytes=len(padding),
                    sha256=hashlib.sha256(part).hexdigest()))
                digests[port].update(part+padding);tails[port]+=len(part)+len(padding)
    assert tails==[26634240]*4 and all(r["pad_bytes"]==0 for r in shards)
    return shards,[d.hexdigest() for d in digests]


def counts(inner,rows):
    stride=inner//32*34
    return dict(host_weight=rows*stride, host_activation=stride,
        pl_activation=4*aligned(stride),pl_weight=rows*stride,pl_output=rows*8)


def run(args):
    out=args.out;out.mkdir(parents=True,exist_ok=True)
    shards,arena_sha=layout(args.model)
    with (out/"shards.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,shards[0],lineterminator="\n");w.writeheader();w.writerows(shards)
    per_op={role:counts(*d) for role,d in ROLES.items()}
    totals={k:18*sum(v[k] for v in per_op.values()) for k in next(iter(per_op.values()))}
    assert totals["host_weight"]==106536960
    # Joined Q,K,V and gate,up are independent siblings sharing their activation.
    groups={"QKV":(640,1536),"O":(1024,640),"gate_up":(640,4096),"down":(2048,640)}
    scenarios=[]
    for name,ops in (("separate",ROLES),("grouped",groups)):
        for eta in (0.5,0.8,1.0):
            roofs=[]; read_floors=[];write_floors=[]
            for inner,rows in ops.values():
                g=counts(inner,rows)
                # 4 independent 128-bit lanes at 125 MHz, full work balanced for these shapes.
                read=(g["pl_weight"]+g["pl_activation"])/(8e6*eta)
                write=g["pl_output"]/(8e6*eta)
                read_floors.append(read);write_floors.append(write)
                roofs.append(max(read,write))
            intrinsic=sum(roofs)*18
            # Linux only promises a requested sleep range, not a periodic wakeup.
            # Compare a fixed illustrative wait interval after an immediate check
            # with spin until completion/250 us followed by the identical interval.
            for spin_us in (100,250):
                limit=spin_us/1000
                for wait_us in (10,25,40):
                    interval=wait_us/1000
                    def sleeping(t):
                        return math.ceil(t/interval)*interval
                    def spin_then_sleep(t):
                        return min(t,limit)+sleeping(max(0,t-limit))
                    idle_ms=18*sum(sleeping(t) for t in roofs)
                    early_ms=18*sum(spin_then_sleep(t) for t in roofs)
                    scenarios.append(dict(schedule=name,utilization=eta,sleep_us=wait_us,spin_us=spin_us,
                          logical_launches=18*len(ops),read_floor_ms=18*sum(read_floors),
                          shared_rw_floor_ms=18*(sum(read_floors)+sum(write_floors)),
                          sleep_collective_ms=idle_ms,spin_collective_ms=early_ms,
                          estimated_wall_delta_ms=idle_ms-early_ms,
                          estimated_spin_core_ms=18*sum(min(t,limit) for t in roofs)))
    extents={}
    for r in shards:
        key=(r["extent_group"],r["port"])
        extents[key]=max(extents.get(key,0),r["extent_offset"]+r["shard_bytes"])
    assert len(extents)==72 and set(extents.values())=={1479680}
    allocation=dict(driver_extent_count=len(extents),useful_bytes_per_extent=1479680,
        page_bytes=4096,rounded_bytes_per_extent=aligned(1479680,4096),
        active_resident_dma_bytes=sum(aligned(n,4096) for n in extents.values()),
        total_padding=sum(aligned(n,4096)-n for n in extents.values()),
        hypothetical_four_extent_active_bytes=4*aligned(26634240,4096))
    result=dict(driver_allocation=allocation,model_sha256=EXPECTED_MODEL,catalog_order="lexicographic complete GGUF tensor name",tensor_count=126,
        per_shard_bytes=26634240,arena_sha256=arena_sha,per_role=per_op,per_B1_forward=totals,
        scenarios=scenarios)
    (out/"geometry.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("model",type=Path);p.add_argument("out",type=Path)
    run(p.parse_args())
