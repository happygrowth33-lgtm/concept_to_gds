#!/usr/bin/env python3
"""Replay local demand addresses and predict each physical AR/AW in decode position six."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path


def decode(path):
    with path.open() as f:
        return [(int(row["pc"]), int(row["op"]), row["event"], int(row["address"]), int(row["beats"]))
                for row in csv.DictReader(f)]


def signature(events):
    return hashlib.sha256("".join(",".join(map(str,r))+"\n" for r in events).encode()).hexdigest()


def replay(demand, arenas, mode):
    # Two fully associative lines, invalid slots first, then round-robin on fill.
    # Record which fetched words were ever returned before replacement/invalidating.
    slots = [None,None]
    victim = 0
    traffic = []
    count = Counter()

    def discard(i):
        if slots[i] is not None:
            _,used = slots[i]
            count["fill_beats_ever_demanded"] += len(used)
            count["fill_beats_never_demanded"] += 16-len(used)
            slots[i] = None

    for pc,op,event,address,n in demand:
        if event=="T":
            discard(0)
            discard(1)
            continue
        if event not in ("r","w") or n!=1 or address%16:
            raise ValueError("Malformed logical event")
        base=address&~255
        offset=(address-base)//16
        if event=="w":
            for i,slot in enumerate(slots):
                if mode=="flush_all" or (slot is not None and slot[0]==base):
                    discard(i)
            traffic.append((pc,op,"W",address,1))
            count["demand_writes"] += 1
            continue
        count["demand_reads"] += 1
        hit=next((slot for slot in slots if slot is not None and slot[0]==base),None)
        if hit is not None:
            count["hits"] += 1
            hit[1].add(offset)
            continue
        contiguous=any(lo<=base and base+256<=hi for lo,hi in arenas)
        if mode=="one_beat" or not contiguous:
            traffic.append((pc,op,"R",address,1))
            count["single_read_misses"] += 1
            continue
        i=next((i for i,s in enumerate(slots) if s is None),victim)
        discard(i)
        slots[i]=(base,{offset})
        victim=1-i
        traffic.append((pc,op,"R",base,16))
        count["line_read_misses"] += 1
    discard(0)
    discard(1)
    ar=count["single_read_misses"]+count["line_read_misses"]
    read_beats=count["single_read_misses"]+16*count["line_read_misses"]
    count.update(ar=ar,read_beats=read_beats,physical_read_bytes=16*read_beats,
                 logical_read_bytes=16*count["demand_reads"],net_extra_read_beats=read_beats-count["demand_reads"])
    if ar+count["hits"]!=count["demand_reads"] or count["fill_beats_never_demanded"]+count["fill_beats_ever_demanded"]!=16*count["line_read_misses"]:
        raise ValueError("Prediction accounting mismatch")
    return count,traffic


def compare(expected, actual):
    example=next(({"index":i,"expected":a,"actual":b} for i,(a,b) in enumerate(zip(expected,actual)) if a!=b),None)
    return {"match":expected==actual,"count_expected":len(expected),"count_actual":len(actual),
            "sha256_expected":signature(expected),"sha256_actual":signature(actual),"first_mismatch":example}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline",type=Path,help="Original M4 decode-local.csv")
    p.add_argument("candidate",type=Path,help="Line-buffered decode-local.csv at the same latency")
    p.add_argument("arenas",type=Path)
    args=p.parse_args()
    arenas=[]
    for line in args.arenas.read_text().splitlines():
        _,base,n,_=line.split("\t")
        arenas.append((int(base),int(base)+int(n)))
    b=decode(args.baseline);c=decode(args.candidate)
    deck=[list(map(int,line.split())) for line in args.arenas.with_name("expected.tsv").read_text().splitlines()]
    local=[row for row in deck if row[0]==6 and row[2] in {1,2,3,4,5,7,8,9,10,11,12}]
    for events in (b,c):
        if [(e[0],e[1]) for e in events if e[2]=="T"]!=[(row[1],row[2]) for row in local]:
            raise ValueError("Incomplete position-six local retirement sequence")
        logical=Counter((pc,op,t) for pc,op,t,_,_ in events if t in ("r","w"))
        for row in local:
            if [logical[row[1],row[2],t]*16 for t in ("r","w")]!=row[11:13]:
                raise ValueError("Decode demand bytes differ from frozen descriptor")
    demand=lambda events:[e for e in events if e[2] in ("r","w","T")]
    accepted=lambda events:[e for e in events if e[2] in ("R","W")]
    output={"baseline_vs_candidate_demand_order":compare(demand(b),demand(c))}
    for label,events in (("baseline",b),("candidate",c)):
        report={}
        for mode in ("one_beat","selective","flush_all"):
            counts,transactions=replay(demand(events),arenas,mode)
            reference=accepted(b if mode=="one_beat" else c)
            check=compare(transactions,reference)
            if (label,mode) in (("baseline","one_beat"),("candidate","selective")) and not check["match"]:
                raise ValueError(f"{label} {mode} failed actual address/length/order check: {check}")
            report[mode]={"counts":counts,"vs_physical_"+("baseline" if mode=="one_beat" else "candidate"):check}
        output[label+"_demand_trace"]=report
    print(json.dumps(output,indent=2,sort_keys=True))


if __name__=="__main__":
    main()
