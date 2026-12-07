#!/usr/bin/env python3
"""Score one complete R19 replay against the frozen resident fixture and A53 oracle."""
import argparse
import csv
import hashlib
import importlib.util
import json
from collections import Counter, defaultdict
from pathlib import Path

LOCAL = {1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12}
M4_RECEIPT = "b74be301cc74a0a54dc2ab2d043949d0c5c336daea9b23671af8d94dff8ee916"


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load_module(name, path, pin):
    require(digest(path) == pin, f"Unpinned checker {path}")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def numeric_csv(path):
    with path.open() as source:
        for row in csv.DictReader(source):
            yield {k: int(v) for k, v in row.items()}


def check_stats(run, rd_latency, wr_latency, commands):
    sums = defaultdict(Counter)
    seen = set()
    traffic = defaultdict(Counter)
    for row in numeric_csv(run/"axi.csv"):
        p, pc, op, hp = [row[k] for k in ("position", "pc", "op", "hp")]
        key = p, pc
        require((p, pc, hp) not in seen and hp in range(4) and commands[key][0] == op, "Invalid AXI key")
        seen.add((p, pc, hp))
        ar, r, aw, w, b = [row[k] for k in ("ar", "r", "aw", "w", "b")]
        require(aw == b and ar <= r <= 256*ar and aw <= w <= 256*aw and
                row["wbytes"] <= w*16, "Invalid beat accounting")
        for count, prefix, minimum in [(ar, "first", rd_latency), (b, "b", wr_latency),
                                       (r-ar, "intraburst_idle", 0)]:
            total, lo, hi = [row[prefix+"_"+k] for k in ("sum", "min", "max")]
            if count:
                require(minimum <= lo <= hi and count*lo <= total <= count*hi, "Invalid response timing")
            else:
                require(total == lo == hi == 0, "Nonzero empty timing aggregate")
        vals = traffic[key]
        vals.update(dict(rd=16*r, wr=row["wbytes"], ar=ar, b=b))
        phase = "decode6" if p == 6 else "prefill0_5"
        for group in ("all", "local" if op in LOCAL else f"op{op}", f"opcode_{op}"):
            summary = sums[phase,group,hp]
            for k in ("ar", "r", "aw", "w", "b", "wbytes", "arstall", "rstall", "awstall",
                      "wstall", "bstall", "first_sum", "b_sum", "intraburst_idle_sum"):
                summary[k] += row[k]
            for k in ("rpeak", "wpeak", "first_max", "b_max", "intraburst_idle_max"):
                summary[k] = max(summary[k],row[k])
            for n,k in ((ar,"first_min"), (b,"b_min"), (r-ar,"intraburst_idle_min")):
                if n:
                    summary[k] = min(summary.get(k,row[k]),row[k])
    require(len(seen) == 4*len(commands), "Missing per-port sidecar record")
    for key, (op, logical_r, logical_w, rd, wr, ar, b, _) in commands.items():
        require([traffic[key][k] for k in ("rd","wr","ar","b")] == [rd,wr,ar,b],
                f"Handshake sidecar disagrees with retirement {key}")
    logical = {}
    for row in numeric_csv(run/"logical.csv"):
        key = row["position"],row["pc"]
        op, lr, lw, rd, _, ar, _, _ = commands[key]
        require(key not in logical and op == row["op"] and op in LOCAL and
                (lr,lw,rd,ar) == (16*row["demand_read_beats"],16*row["demand_write_beats"],
                                  16*row["physical_read_beats"],row["ar"]), "Logical command accounting")
        logical[key] = row
    require(set(logical) == {key for key,c in commands.items() if c[0] in LOCAL}, "Missing logical record")
    return {":".join(map(str,k)): v for k,v in sorted(sums.items())}, logical


def check_local_decode(run, logical):
    counts = defaultdict(Counter)
    retires = []
    with (run/"decode-local.csv").open() as f:
        for row in csv.DictReader(f):
            pc, op, address, n = [int(row[k]) for k in ("pc","op","address","beats")]
            key = 6, pc
            require(key in logical and op == logical[key]["op"], "Bad decode trace key")
            event = row["event"]
            if event == "T":
                require(n == address == 0, "Malformed retirement marker")
                retires.append(pc)
            else:
                require(event in ("r","w","R","W") and n > 0 and address % 16 == 0, "Malformed local transaction")
                counts[pc][event] += 1
                counts[pc][event+"_beats"] += n
    require(retires == sorted(pc for pos,pc in logical if pos==6), "Decode retirement markers")
    for pc in retires:
        row, c = logical[(6,pc)], counts[pc]
        require([c[k] for k in ("r","w","R","R_beats","W_beats")] ==
                [row[k] for k in ("demand_read_beats","demand_write_beats","ar","physical_read_beats","demand_write_beats")],
                "Decode address trace count")
    return sum(counts.values(),Counter())


def mmio_intervals(commands, observed_request_cycles):
    """Reconstruct host token() call spans from measured issue-to-retire cycles."""
    # Four reset edges, seven ABI reads, eight configuration writes, begin
    # doorbell, one unsuccessful status poll plus 1024 ticks, final status,
    # quiescence and three retirement-counter reads. Each MMIO op takes two.
    startup = 4 + 7*2 + 8*2 + 2 + 1026 + 5*2
    per_position = []
    for p in range(7):
        durations = [c[-1] for (position, pc),c in commands.items() if position==p and pc>0]
        # token() writes ID, position, gather and doorbell (eight edges).
        # Its first status read starts one edge before first descriptor issue.
        # Consecutive issues add two fetch/issue edges after prior retirement.
        # Published status can be sampled two edges after final retirement.
        first_poll_to_published = sum(durations) + 2*(len(durations)-1) + 3
        failed_polls = (first_poll_to_published + 1025)//1026
        # One final status read, one quiescence read, three counter reads,
        # and on the two gather positions one returned-token read.
        end_reads = 5 + int(p>=5)
        per_position.append(8 + failed_polls*1026 + end_reads*2)
    require(startup+sum(per_position)==observed_request_cycles, "MMIO cycle reconstruction disagrees with full summary")
    return {"method":"Reconstructed from measured command durations and frozen host/scheduler transitions; "
                     "whole-request sum checked against the observed final clock.",
            "startup_clocks":startup,"token_call_clocks_by_position":per_position,
            "post_first_token_decode_clocks":per_position[6],
            "prompt_to_final_from_first_token_call_clocks":sum(per_position)}


def score(campaign, run, rd_latency, wr_latency):
    old = campaign/"attention-m4-integ-run"
    # This is the sealed R18 baseline verifier and native byte oracle.
    m4 = json.loads((old/"receipt.json").read_text())
    require(digest(old/"receipt.json") == M4_RECEIPT, "Frozen baseline receipt")
    core = load_module("resident_audit",campaign/"board/ffn4-stalled-audit/validate.py",m4["reused_validator_sha256"])
    scorer = load_module("frozen_scorer",campaign/"full-acceptance/systems/ssd_npu/kv260_full_acceptance/resident/score.py",core.SCORER)
    fixture = campaign/"ffn4-exact-run/sys-fixture"
    require(digest(fixture/"fixture.json")==core.FIXTURE,"Frozen input manifest")
    manifest=json.loads((fixture/"fixture.json").read_text())
    for name,pin in manifest["fixture_files_sha256"].items():
        require(digest(fixture/name)==pin, f"Frozen fixture {name}")
    for arena in manifest["arenas"]:
        if arena["path"]:
            require(digest(Path(arena["path"]))==arena["sha256"], f"Frozen arena {arena['name']}")
    require((run/"full.code").read_text().strip()=="0" and (run/"full.err").stat().st_size==0,"Incomplete replay")
    raw=(run/"full.csv").read_bytes()
    deck={tuple(r[:2]):tuple(r) for r in
          (list(map(int,s.split())) for s in (fixture/"expected.tsv").read_text().splitlines())}
    audited,order,_ = core.audit_trace(raw,deck,fixture,scorer)
    index=campaign/"full-runtime-data/a53-native/short.index.json"
    capture=index.with_name("short.proj.bin")
    require(digest(index)==core.INDEX and digest(capture)==core.CAPTURE,"Native oracle inputs")
    jobs={(j["phase"],j["tensor"]):j for j in json.loads(index.read_text())["jobs"]}
    native=core.native_order_bytes(capture.read_bytes(),jobs,order,(run/"ffn-in.bin").read_bytes(),
                                   (run/"ffn-out.bin").read_bytes())
    commands={}
    for row in csv.reader(raw.decode().splitlines()):
        if row[0]=="retire":
            pos,pc,*fields=map(int,row[1:])
            require((pos,pc) not in commands,"Repeated retirement")
            commands[pos,pc]=fields
    stats,logical=check_stats(run,rd_latency,wr_latency,commands)
    addresses=check_local_decode(run,logical)
    reference=old/"sys-29b79f2-normal"
    for name in ("ffn-in.bin","ffn-out.bin"):
        require(digest(reference/name)==digest(run/name),f"Golden M4 {name}")
    phases=defaultdict(Counter)
    for (pos,pc),(op,lr,lw,rd,wr,ar,b,cycles) in commands.items():
        phase="decode6" if pos==6 else "prefill0_5"
        for group in ("all","local" if op in LOCAL else f"op{op}",f"opcode_{op}"):
            phases[phase,group].update(dict(commands=1,cycles=cycles,logical_reads=lr,physical_reads=rd,
                                           writes=wr,ar=ar,b=b))
    return {"result":"PASS","requested_first_r_and_b_cycles":[rd_latency,wr_latency],
             "mmio_interval_reconstruction":mmio_intervals(commands,audited["frozen_score"]["cycles"]),
           "native_a53":native,"frozen_replay_audit":audited,"phase_command_sums":{
                ":".join(k):v for k,v in sorted(phases.items())},"per_engine_port":stats,
            "decode_local_trace":addresses,"hashes":{name:digest(run/name) for name in
               ("full.csv","ffn-in.bin","ffn-out.bin","axi.csv","logical.csv","decode-local.csv")},
            "nominal_reference_trace_byte_identical":digest(reference/"full.csv")==digest(run/"full.csv")}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign",type=Path)
    parser.add_argument("run",type=Path)
    parser.add_argument("read_latency",type=int)
    parser.add_argument("write_latency",type=int)
    parser.add_argument("--require-nominal-alias",action="store_true")
    args=parser.parse_args()
    result=score(args.campaign,args.run,args.read_latency,args.write_latency)
    if args.require_nominal_alias:
        require(result["nominal_reference_trace_byte_identical"],"Nominal alias drift")
    print(json.dumps(result,indent=2,sort_keys=True))
