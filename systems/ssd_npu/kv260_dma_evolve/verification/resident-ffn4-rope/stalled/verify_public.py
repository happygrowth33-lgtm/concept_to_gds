#!/usr/bin/env python3
"""Verify public ordered-event transcripts, without access to private native/model data."""
import argparse
import collections
import csv
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from validate import FIXTURE, audit_trace, digest, need, sha

def visible_receipt(raw, request, deck):
    counters = collections.defaultdict(collections.Counter)
    hp = collections.defaultdict(collections.Counter)
    port_window = {}
    engine_records = {}
    summary = None
    ddr_ids, ids = [], []
    expected = [(0,0)]
    for pos in range(7):
        last = request["warmup_last"] if pos < 5 else request["gather_last"]
        expected.extend((pos,i) for i in range(1,last+1))
    i = 0
    for kind,*fields in csv.reader(raw.decode("ascii").splitlines()):
        row = tuple(map(int,fields))
        if kind == "port":
            pos, pc, h, rd, wr, ar, b = row
            need(0 <= h < 4 and h not in port_window and min(rd,wr,ar,b) >= 0 and any(row[3:]), "invalid HP record")
            port_window[h] = row
            hp[h].update(dict(zip(("r_bytes","w_bytes","ar","b"),row[3:])))
        elif kind == "retire":
            pos,pc,op,lr,lw,rd,wr,ar,b,cy = row
            need(i < len(expected) and (pos,pc)==expected[i],"incorrect retirement order")
            desc=deck[pos,pc]
            need((op,lr,lw)==(desc[2],desc[11],desc[12]),"descriptor differs")
            need(lr<=rd and bool(lr)==bool(rd) and lw==wr and cy>0 and rd%16==0 and 16*ar<=rd<=4096*ar and b<=wr<=4096*b,"invalid physical traffic")
            need(all(r[:2]==(pos,pc) for r in port_window.values()) and tuple(sum(r[j] for r in port_window.values()) for j in range(3,7)) == row[5:9],"HP/retirement totals differ")
            if op==14:
                need(set(port_window)==set(range(4)) and all(r[3]>0 for r in port_window.values()),"head four-port reads")
            port_window.clear()
            i+=1
            counters[op].update(commands=1,r_bytes=rd,w_bytes=wr,ar=ar,b=b,cycles=cy)
        elif kind=="ddr_token":
            step=len(ddr_ids)
            need(step<2 and row==(5+step,request["expected_ids"][step]) and i==len(expected)-(1-step)*request["gather_last"],"DDR token retirement")
            ddr_ids.append(row[1])
        elif kind=="token":
            step=len(ids)
            need(step<2 and len(ddr_ids)==step+1 and row==(step,ddr_ids[step]) and i==len(expected)-(1-step)*request["gather_last"],"token publication")
            ids.append(row[1])
        elif kind=="engine":
            op,*values=row
            need(op not in engine_records,"duplicate engine record")
            engine_records[op]=values
        elif kind=="summary":
            need(summary is None and len(row)==3,"summary format")
            summary=row
        else:
            need(kind=="ffn","unrecognized event")
    need(not port_window and i==len(expected) and list(request["expected_ids"])==ddr_ids==ids,"incomplete request")
    need(engine_records=={op:[counts[k] for k in ("commands","r_bytes","w_bytes","ar","b")] for op,counts in counters.items()},"engine summary disagrees")
    need(summary is not None and summary[:2]==(i,30) and summary[2]>=sum(c["cycles"] for c in counters.values()),"retirement/watcher/cycle summary")
    delivery=b"".join(bytes.fromhex(request["pieces_hex"][str(j)]) for j in ids)
    need(delivery.hex()==request["expected_prefix_hex"],"delivery bytes")
    return {"commands":i,"engine":{str(k):dict(v) for k,v in counters.items()},"hp_ports":{str(k):dict(v) for k,v in hp.items()},"cycles":summary[2],
            "delivered_byte_count":len(delivery),"exact_delivered_token_count":len(ids)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for field in ("normal_csv","stalls_csv","fixture_dir","receipt"):
        p.add_argument(field,type=Path)
    a=p.parse_args()
    receipt=json.loads(a.receipt.read_text())
    f=a.fixture_dir
    need(receipt["result"]=="PASS" and sha(f/"fixture.json")==FIXTURE==receipt["fixture_sha256"],"wrong fixture or private receipt")
    need(sha(Path(__file__).with_name("validate.py"))==receipt["validator_sha256"],"private validator hash changed")
    fixture=json.loads((f/"fixture.json").read_text())
    for name in ("request.json","expected.tsv"):
        need(sha(f/name)==fixture["fixture_files_sha256"][name],"frozen public input hash")
    request=json.loads((f/"request.json").read_text())
    deck={r[:2]:r for r in (tuple(map(int,s.split())) for s in (f/"expected.tsv").read_text().splitlines())}
    traces=[]
    cycles={}
    for label,path in (("normal",a.normal_csv),("stalls",a.stalls_csv)):
        raw=path.read_bytes()
        expected=receipt["runs"][label]
        need(digest(raw)==expected["sha256"]["full.csv"],"raw trace hash")
        facts,_,events=audit_trace(raw,deck,None,None)
        for k in ("row_counts","scorer_input_sha256","ffn_cycles","published_token_ids","retired_token_ids"):
            need(facts[k]==expected[k],"disagreeing FFN or token receipt "+k)
        visible=visible_receipt(raw,request,deck)
        for k,v in visible.items():
            need(v==expected["frozen_score"][k],"disagreeing scored field "+k)
        cycles[label]=visible["cycles"]
        traces.append(events)
    need(traces[0]==traces[1],"ordered rows differ across profiles")
    print(json.dumps({"result":"PASS","scope":"Public trace-only replay of retirement, DMA, token delivery, reported watcher count and cycle records. Native/model/watcher payloads and source/binary provenance require the full private validator.","cycles":cycles,"receipt_sha256":sha(a.receipt)},sort_keys=True))

if __name__=="__main__":
    main()
