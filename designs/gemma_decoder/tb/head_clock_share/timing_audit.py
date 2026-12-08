"""Audit scalar img03 launch timing, using only observable launch and AXI quantities."""
import argparse
import csv
import gzip
import hashlib
import io
import json
import math
from pathlib import Path

from analyze import TRACE_SHA, TIMING_SHA, pinned, require

ROM = "c5d443cf226155362ddb5c71faf1a9a590ef8e4ff3f2446bc75ad4acbe0450a4"
GEOMETRY = "482648fbe38d845091225d5c99dda747f7bc29d72afc26e60ddd7846ce6dcadc"
AXI_SHA = "22841f38cf1230dc3ab37050a46414bac7ca946590fdbf5f68c33cd7914dfe3e"
METRICS = ("read_bytes", "write_bytes", "ar_transactions", "b_responses", "service_cycles")


def read_trace(directory, name, sha):
    path = directory/name
    data = path.read_bytes() if path.exists() else gzip.decompress((directory/(name+".gz")).read_bytes())
    return pinned(data, sha)


def simulated(directory):
    commands = [{} for _ in range(21)]
    for r in csv.reader(io.StringIO(read_trace(directory,"full.csv",TRACE_SHA))):
        if r[0] == "retire" and int(r[2]):
            commands[int(r[1])][int(r[2])] = (int(r[3]), *map(int,r[6:11]))
    timing = list(csv.DictReader(io.StringIO(read_trace(directory,"position-timing.csv",TIMING_SHA))))
    axi = csv.DictReader(io.StringIO(read_trace(directory,"axi.csv",AXI_SHA)))
    tail_bus = {pc: dict(ar=0,r_beats=0,aw=0,w_beats=0,b=0,wbytes=0) for pc in (543,544,545)}
    for r in axi:
        pc = int(r["pc"])
        if int(r["position"]) == 5 and pc in tail_bus:
            for dst,src in zip(tail_bus[pc],("ar","r","aw","w","b","wbytes"),strict=True):
                tail_bus[pc][dst] += int(r[src])
    def total(pos, pcs):
        return {k:sum(commands[pos][pc][i] for pc in pcs) for i,k in enumerate(METRICS,1)}
    for i,cmds in enumerate(commands):
        require(list(cmds)==list(range(1,543 if i<5 else 546)),"unexpected descriptor sequence")
    for pc,axi_counts in tail_bus.items():
        op,rb,wb,ar,b,_ = commands[5][pc]
        require((16*axi_counts["r_beats"],axi_counts["wbytes"],axi_counts["ar"],axi_counts["b"],axi_counts["aw"])
                == (rb,wb,ar,b,b),"byte/strobe/response mismatch")
        axi_counts.update(op=op)
    pos = []
    for i,r in enumerate(timing):
        wall = int(r["end_cycle"])-int(r["start_cycle"])
        body = total(i,range(1,543))["service_cycles"]
        tail = total(i,range(543,546))["service_cycles"] if i>=5 else 0
        pos.append({"position":i,"mmio_wall_cycles":wall,"common_service":body,"tail_service":tail,
                    "unattributed_wall_cycles":wall-body-tail})
    s = lambda n: pos[n]["common_service"]+pos[n]["tail_service"]
    w = lambda n: pos[n]["mmio_wall_cycles"]
    return {"scope":"RTL trace only; CSR 0x50 was not sampled","source_trace_sha256":TRACE_SHA,
            "position_timing_sha256":TIMING_SHA,"axi_sha256":AXI_SHA,
            "position0_common":total(0,range(1,543)),
            "position5_tail_by_pc":tail_bus,"position5_three_extra":total(5,range(543,546)),
            "position5_last_six":total(5,range(540,546)),
            "common_op17_at_pc540":{str(i):dict(zip(METRICS,commands[i][540][1:])) for i in (4,5)},
            "adjacent_gather":{"actual_common_growth":pos[5]["common_service"]-pos[4]["common_service"],
                    "actual_tail":pos[5]["tail_service"],"service_difference":s(5)-s(4),
                    "wall_difference":w(5)-w(4),"previous_wall_slope":w(4)-w(3),
                    "wall_difference_minus_previous_slope":w(5)-2*w(4)+w(3),
                    "error_versus_measured_tail_service":w(5)-2*w(4)+w(3)-pos[5]["tail_service"]},
            "positions":pos},timing


def routed_period(identity,physical):
    live = identity["identity"]
    source = physical["source"]
    clk = physical["physical"]["decoder_clock"]
    pl0 = physical["physical"]["pl0_clock"]
    require(physical["scope"]=="verified-physical-run" and live["routed_decoder_clock"]==clk and
            source['geometry_sha256']==live['nexus,geometry-sha256']==GEOMETRY and
            source['roms']['deck.hex']==live['nexus,rom-sha256']==ROM,"incompatible routed source/clock identity")
    require(source["physical_commit"]=="cb952992c6248db7253c5cc91efaf6c4eefbde1d" and
            source["rtl_commit"]=="692b0fa99a6774530a119c5d3be207e87f4090b2" and
            source["archive_sha256"]=="0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec",
            "not the selected scalar img03")
    image = physical['payload']['bitstream_bin_sha256']
    require(len(image)==64 and all(c in '0123456789abcdef' for c in image) and
            live['nexus,bitstream-sha256']==image,"image mismatch")
    require(live["compatible"]=="nexus,kv260-gemma-decoder-ffn4-1.0" and pl0["name"]=="pl0_ref" and
            abs(pl0["bd_hz"]-100000000)<=100000 and abs(clk["bd_hz"]-125000000)<=125000 and
            abs(pl0["period_ns"]-10)<=0.02 and abs(clk["period_ns"]-8)<=0.02 and
            math.isclose(clk["frequency_mhz"],1000/clk["period_ns"],abs_tol=0.000001) and
            type(live["pl0_ref_hz"]) is int and live["pl0_ref_hz"]>0,"missing or contradictory img03 clocks")
    # Frequency ratio of this clock wizard is fixed by the physical record.
    return 1e9/live["pl0_ref_hz"]*clk["period_ns"]/pl0["period_ns"]


def board(path,identity,physical,timing):
    period = routed_period(identity,physical)
    text = path.read_text()
    if path.suffix == ".jsonl":
        require(identity["trace_sha256"]==hashlib.sha256(path.read_bytes()).hexdigest(),
                "standalone JSONL needs its matching diagnostic identity receipt")
        events = [json.loads(l) for l in text.splitlines()]
        init, *cmds, result = events
        require(init["event"]=="initialized" and init["backend"]=="physical" and init["native_math"] is False and
                init["package"]=="gde1-ffn4" and init["rom_sha256"]==ROM and init["geometry_sha256"]==GEOMETRY and
                result["event"]=="complete" and result["physical"] is True and result["backend"]=="physical",
                "incomplete/nonphysical runtime trace")
        elapsed = result["request_elapsed_ns"]
        form = "runtime JSONL"
    else:
        result = json.loads(text)
        require(result["cpu_numeric_backend"] is False and result["host_affinity"]==[0,1,2],"wrong timed arm")
        cmds = result["commands"]
        receipts = result["raw_command_receipts"]
        require(len(receipts)==len(cmds)==len(result["quiet_after_command"]),"receipt count")
        for c,r,q in zip(cmds,receipts,result["quiet_after_command"],strict=True):
            begin = c["command"]=="BEGIN"
            gather = c.get("gather",False)
            status = 18 if begin else 10 if gather else 2
            require(r==[status,int(gather),c.get("output") or 0,c["issued"],c["retired"],0,c["cycles"],c["last_pc"]]
                    and q==[status,3,0,1],"counter, output or fence mismatch")
        elapsed = round(result["elapsed_s"]*1e9)
        form = "timed bracket child"
    require(result["eog"] is False and elapsed>0 and len(cmds)==22 and cmds[0]["command"]=="BEGIN","scope")
    require(result["prompt_ids"]==[int(r["input_id"]) for r in timing[:6]] and
            result["output_ids"]==[int(r["mmio_result"]) for r in timing[5:]],"not selected short16 request")
    require(type(cmds[0]["epoch"]) is int and 1<=cmds[0]["epoch"]<=65535,"invalid epoch")
    rows = []
    for i,c in enumerate(cmds):
        begin = i==0
        gather = i>=6
        count = 1 if begin else 545 if gather else 542
        require(c["epoch"]==cmds[0]["epoch"] and c["issued"]==c["retired"]==count and
                c["last_pc"]==(0 if begin else count),"epoch/retirement boundaries")
        ticks = c["cycles"]
        require(type(ticks) is int and 0<ticks<2**32,"missing/out-of-range cycle count")
        if begin:
            continue
        r = timing[i-1]
        require(c["command"]=="TOKEN" and c["position"]==i-1 and c["gather"] is gather and
                c["input"]==int(r["input_id"]) and c["output"]==(int(r["mmio_result"]) if gather else None),
                "bad TOKEN feedback")
        ns = c["submit_wall_ns"]
        require(type(ns) is int and 0<ns<2**32*period and ticks*period<=ns,"timer/wrap inconsistency")
        rows.append({"position":i-1,"csr_cycles":ticks,"submit_wall_ns":ns,
                     "inferred_busy_ns":ticks*period,"outside_busy_ns":ns-ticks*period})
    submit_ns = sum(r["submit_wall_ns"] for r in rows)
    require(cmds[0]["cycles"]*period<=elapsed-submit_ns<2**32*period,
            "BEGIN wrap or inconsistent request wall intervals")
    if form == "timed bracket child":
        require(identity["phase"]=="candidate" and len(identity["rounds"])==3, "missing timed cohort")
        hits = [r["short"] for r in identity["rounds"] if
                r["short"]["cycles"]==sum(c["cycles"] for c in cmds) and
                math.isclose(r["short"]["request"]["prompt_to_final_tok_s"],16/result["elapsed_s"],
                             rel_tol=1e-12,abs_tol=0)]
        require(len(hits)==1, "child not uniquely matched to candidate phase")
    return {"format":form,"image_sha256":physical["payload"]["bitstream_bin_sha256"],"inferred_period_ns":period,
            "scope":"per-TOKEN aggregate only; routed ratio times recorded Linux PL reference rate",
            "begin_cycles_without_submit_wall":cmds[0]["cycles"],"request_ns":elapsed,
            "sum_token_submit_ns":submit_ns,"outside_token_submit_ns":elapsed-submit_ns,
            "positions":rows,"cycles_pos5_minus_pos4":rows[5]["csr_cycles"]-rows[4]["csr_cycles"]}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    for name in ("board-trace","identity","physical-receipt"):
        parser.add_argument("--"+name,type=Path)
    args=parser.parse_args()
    optional=(args.board_trace,args.identity,args.physical_receipt)
    require(all(optional) or not any(optional),"provide all three physical input files")
    report,timing=simulated(args.archive)
    if all(optional):
        report["board"]=board(args.board_trace,json.loads(args.identity.read_bytes()),
                              json.loads(args.physical_receipt.read_bytes()),timing)
    print(json.dumps(report,indent=2,allow_nan=False))
