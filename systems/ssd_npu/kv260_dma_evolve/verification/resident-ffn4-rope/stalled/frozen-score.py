#!/usr/bin/env python3
"""Check captured real handshakes and output identity against the frozen deck."""

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check(fixture, capture, mode):
    request=json.loads((fixture/"request.json").read_text())
    pin=json.loads((fixture/"fixture.json").read_text())
    require(pin["request_sha256"]==sha(fixture/"request.json") and
            pin["expectations_sha256"]==sha(fixture/"expected.tsv"),"Expectation digest mismatch")
    deck={}
    for line in (fixture/"expected.tsv").read_text().splitlines():
        fields=[int(item) for item in line.split()]
        deck[tuple(fields[:2])]=(fields[2],fields[11],fields[12])
    prompt_n=len(request["prompt_ids"])
    next_index=request["prefix_next_index"]
    next_op=deck[(0,next_index)][0]
    if mode=="full":
        expected=[(0,0)]
        for position in range(prompt_n+1):
            last=request["warmup_last"] if position<prompt_n-1 else request["gather_last"]
            expected.extend((position,index) for index in range(1,last+1))
    else:
        expected=[(0,index) for index in range(next_index)]*2
    ids=[]
    ddr_ids=[]
    stopped=[]
    summary=None
    retired=0
    engine=defaultdict(Counter)
    engine_receipt={}
    ports=defaultdict(Counter)
    pending_ports={}
    chip=request["gather_last"]==545
    cycle_total=0
    with capture.open() as streams:
        for kind,*row in csv.reader(streams):
            nums=list(map(int,row))
            if kind=="retire":
                position,index,op,logical_rd,logical_wr,r_bytes,w_bytes,ar,b,cycles=nums
                require(retired<len(expected) and expected[retired]==(position,index),
                        f"Incorrect retirement at position {position}, index {index}")
                require((op,logical_rd,logical_wr)==deck[(position,index)],"Descriptor or logical count differs")
                require(logical_rd<=r_bytes and bool(logical_rd)==bool(r_bytes) and logical_wr==w_bytes,
                        "Descriptor byte counts not backed by accepted AXI traffic")
                require(cycles>0 and r_bytes%16==0 and 16*ar<=r_bytes<=4096*ar and b<=w_bytes<=4096*b,
                        "AXI counters imply an impossible transfer")
                if mode=="prefix":
                    require(r_bytes==logical_rd and w_bytes==logical_wr,"Wrong physical prefix byte count")
                if chip:
                    require(all(key[:2]==(position,index) for key in pending_ports),"Port observation not tied to command")
                    require([sum(row[col] for row in pending_ports.values()) for col in range(4)]==
                            [r_bytes,w_bytes,ar,b],"Per-port traffic does not match command")
                    if op==14:
                        require(set(key[2] for key in pending_ports)==set(range(4)) and
                                all(row[0]>0 for row in pending_ports.values()),"Head used fewer than four HP ports")
                    pending_ports.clear()
                retired+=1
                cycle_total+=cycles
                engine[op].update({"commands":1,"r_bytes":r_bytes,"w_bytes":w_bytes,
                                   "ar":ar,"b":b,"cycles":cycles})
            elif kind=="blocked":
                stopped.append((retired,*nums))
            elif kind=="summary":
                require(summary is None,"Duplicate capture summary")
                summary=nums
            elif kind=="engine":
                require(nums[0] not in engine_receipt,"Duplicate engine record")
                engine_receipt[nums[0]]=nums[1:]
            elif kind=="token":
                step=len(ids)
                require(mode=="full" and step<2 and nums[0]==step and len(ddr_ids)==step+1 and
                        retired==len(expected)-(1-step)*request["gather_last"],
                        "Token published ahead of device retirement")
                ids.append(nums[1])
            elif kind=="ddr_token":
                step=len(ddr_ids)
                require(mode=="full" and step<2 and nums[0]==prompt_n-1+step and
                        retired==len(expected)-(1-step)*request["gather_last"],
                        "DDR token appeared without its gather retirement")
                ddr_ids.append(nums[1])
            elif kind=="port":
                position,index,p,*traffic=nums
                key=(position,index,p)
                require(chip and 0<=p<4 and key not in pending_ports and len(traffic)==4 and any(traffic),
                        "Malformed, duplicate or fabricated HP port observation")
                pending_ports[key]=traffic
                ports[p].update(dict(zip(("r_bytes","w_bytes","ar","b"),traffic,strict=True)))
            else:
                raise ValueError("Unknown or user-provided completion event")
    require(retired==len(expected),f"Incomplete resident trace: {retired}/{len(expected)} actual retirements")
    watch_positions=2 if mode=="prefix" else prompt_n+1
    watches=(next_index-1)*watch_positions
    projection_checked=chip and (fixture/"watch-2-5.bin").exists() and (fixture/"watch-9079-5.bin").exists()
    watches+=2*projection_checked
    require(summary and summary[:2]==[retired,watches] and summary[2]>=cycle_total,"Bad summary or watched values")
    require(set(engine_receipt)==set(engine),"Missing engine receipt")
    for op,counts in engine.items():
        require(engine_receipt[op]==[counts[k] for k in ("commands","r_bytes","w_bytes","ar","b")],
                "Engine receipt differs from individual handshakes")
    result={"mode":mode,"commands":retired,"exact_f32_words":watch_positions*1920,
            "exact_q8_bytes":watch_positions*688 if next_index==5 else 0,
            "cycles":summary[2] if summary else None,"engine":dict(engine)}
    if mode=="prefix":
        require(stopped==[(next_index,0,next_index,next_op),(2*next_index,0,next_index,next_op)] and
                not ids,"Prefix fail-closed boundary changed")
        result["next_external_opcode"]={"index":next_index,"op":next_op}
    else:
        require(not stopped and ddr_ids==ids==request["expected_ids"],"Device-generated tokens differ from native A53")
        delivered=b"".join(bytes.fromhex(request["pieces_hex"][str(j)]) for j in ids)
        require(delivered.hex()==request["expected_prefix_hex"],"Tokenizer delivery differs from native A53")
        result["exact_delivered_token_count"]=len(ids)
        result["delivered_byte_count"]=len(delivered)
        if chip:
            require(projection_checked and set(ports)==set(range(4)) and not pending_ports,"Missing full-chip witnesses")
            result["hp_ports"]=dict(ports)
            result["exact_native_projection_f32_words"]=2048
    return result


def run(args):
    if args.mode=="full":
        return check(args.fixture,args.capture,"full")
    accepted={}
    next_index=json.loads((args.fixture/"request.json").read_text())["prefix_next_index"]
    next_op={4:5,5:16}[next_index]
    errors={
        "mutation-data":"Watched DDR result mismatch",
        "mutation-rresp":"Actual endpoint signaled a DDR or arithmetic fault",
        "mutation-bresp":"Actual endpoint signaled a DDR or arithmetic fault",
        "full":f"Full-model operator missing: external opcode {next_op} at PC {next_index}",
    }
    for tag in ("prefix-normal","prefix-stalls",*errors):
        log=args.capture/f"{tag}.csv"
        err=args.capture/f"{tag}.err"
        rc=int((args.capture/f"{tag}.code").read_text())
        if tag in errors:
            require(rc==2 and errors[tag] in err.read_text(),f"Expected rejection absent for {tag}")
            require("token," not in log.read_text(),f"{tag} produced a token after failure")
            if tag=="full":
                with log.open() as f:
                    rows=[list(map(int,numbers)) for kind,*numbers in csv.reader(f) if kind=="retire"]
                require([n[1] for n in rows]==list(range(next_index)) and all(n[0]==0 for n in rows),
                        "Full replay was blocked before exercising the expected prefix")
            accepted[tag]={"status":"rejected","capture_sha256":sha(log),"stderr_sha256":sha(err)}
        else:
            require(rc==0 and not err.read_text(),f"Unclean replay {tag}")
            accepted[tag]=check(args.fixture,log,"prefix")|{"status":"passed","capture_sha256":sha(log)}
    totals=Counter()
    for k,x in accepted["prefix-stalls"]["engine"].items():
        other=accepted["prefix-normal"]["engine"][k]
        for field in ("commands","r_bytes","w_bytes","ar","b"):
            require(x[field]==other[field],"Normal/stalls have different AXI and retirement counts")
        totals.update(x)
    return {"scope":"Verilator source simulation with actual AXI DDR data and external completion tied low",
            "fixture_sha256":sha(args.fixture/"fixture.json"),"suite":accepted,"prefix_totals":dict(totals),
            "full_release_pass":False}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("fixture",type=Path)
    p.add_argument("capture",type=Path)
    p.add_argument("mode",choices=["prefix","full"])
    args=p.parse_args()
    print(json.dumps(run(args),indent=2,sort_keys=True))
