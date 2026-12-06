#!/usr/bin/env python3
"""Drive a real Icarus DUT, then check observed handshakes against the spec."""
import argparse
from collections import Counter, deque
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
STIMULUS = 64
DRAIN = 16
SLOTS = 8
MASK32 = (1 << 32) - 1


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def packed(values):
    return sum((x & 255) << (8*i) for i, x in enumerate(values))


def lanes(word, n):
    return [((word >> (8*i) & 255) ^ 128) - 128 for i in range(n)]


def rng(seed, slot, purpose, epoch=0):
    return random.Random(f"matrix-pilot-v1/{seed}/{slot}/{purpose}/{epoch}")


def storage_records(gen, mode):
    for i in range(STIMULUS):
        if mode == 1:
            q = [gen.choice([-128,127]) for _ in range(8)]
            v = [gen.choice([-128,127]) for _ in range(8)]
            if i % 6 == 0:
                v = [-1-x for x in q]
            elif i % 6 == 1:
                v = list(q)
        else:
            low, high = (-12,12) if mode == 0 else (-128,127)
            q = [gen.randint(low, high) for _ in range(8)]
            v = [gen.randint(low, high) for _ in range(8)]
        score = sum(abs(x-y) for x,y in zip(q,v))
        if mode == 0:
            threshold = gen.randint(16,120)
        elif mode == 1:
            threshold = score
        else:
            threshold = min(2047,max(0,score+(-1,0,1)[i%3]))
        ident = gen.randrange(65536) if mode == 2 else i
        yield packed(q) | packed(v)<<64 | ident<<128 | threshold<<144


def gemm_records(gen, mode):
    remaining = 0
    tile = 0
    for _ in range(STIMULUS):
        if remaining == 0:
            lengths = ((4,), (1,), (1,3,2,7,5,4,9))[mode]
            remaining = lengths[tile % len(lengths)]
            tile += 1
        if mode == 1:
            values = [gen.choice([-128,127,-1,0,1]) for _ in range(8)]
        else:
            extent = (-12,12) if mode == 0 else (-128,127)
            values = [gen.randint(*extent) for _ in range(8)]
        remaining -= 1
        yield packed(values) | int(remaining == 0)<<64


def write_inputs(tmp, design, policy, seed):
    schedule, records = [], []
    for slot,(src,sink,data,reset_mode) in enumerate(policy):
        source, host = rng(seed,slot,"source"), rng(seed,slot,"sink")
        phase_src, phase_sink = source.randrange(13), host.randrange(17)
        for c in range(STIMULUS):
            offer = (True, source.random() < 0.58, (c+phase_src)%13 < 7)[src]
            ready = (True, host.random() < 0.62, (c+phase_sink)%17 >= 11)[sink]
            schedule.append(f"{reset_mode<<2 | ready<<1 | offer:x}")
        for epoch in range(2):
            gen = rng(seed,slot,"data",epoch)
            make = storage_records if design=="storage_filter" else gemm_records
            records.extend(f"{x:039x}" for x in make(gen,data))
    for name, lines in (("schedule",schedule),("records",records)):
        (tmp/name).write_text("\n".join(lines)+"\n")
    return digest(("\n".join(schedule)+"\n"+"\n".join(records)+"\n").encode())


def compile_rtl(design, rtl, rtl_bytes):
    tb = HERE/"review_tb.sv"
    cache = HERE/".cache"
    cache.mkdir(exist_ok=True)
    # Store only fully written products, including when evaluators start together.
    key = digest(design.encode()+rtl_bytes+tb.read_bytes())
    product = cache/(key+".vvp")
    if not product.exists():
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            new = Path(temp)/"model.vvp"
            cmd = ["iverilog","-g2012","-s","review_tb","-o",str(new)]
            if design=="storage_filter":
                cmd.append("-DSTORAGE")
            subprocess.run(cmd+[str(rtl),str(tb)],capture_output=True,text=True,
                           timeout=15,check=True)
            os.replace(new,product)
    return product


def reference_rows(beats):
    return [sum((sum(a[row]*b[col] for a,b in beats) & MASK32) << (32*col)
                for col in range(4)) | ((row==3)<<128) for row in range(4)]


def check_slot(design, policy, slot, rows):
    expected, beats, errors = deque(), [], Counter()
    storage = design=="storage_filter"
    first = None
    held = None
    accepted = emitted = checked = offered = 0
    resets, latencies = [], []
    for c,line in enumerate(rows):
        prefix,sid,idx,rst,iv,ir,ov,ore,payload,observed = line.split()
        if (int(sid),int(idx))!=(slot,c):
            raise ValueError("trace edge sequence mismatch")
        p = int(payload,16)
        try:
            obs = int(observed,16)
        except ValueError:
            obs = None

        def verify(ok, name, **details):
            nonlocal first, checked
            checked += 1
            if not ok:
                errors[name] += 1
                if first is None:
                    first = dict(cycle=c,check=name,**details)

        input_fire = iv=="1" and ir=="1"
        output_fire = ov=="1" and ore=="1"
        if rst=="1":
            resets.append(c)
            verify(ir=="0" and ov=="0","reset_mask",in_ready=ir,out_valid=ov)
            expected.clear()
            beats.clear()
            held=None
            continue
        offered += iv=="1"
        verify(ir in "01" and ov in "01","known_controls",in_ready=ir,out_valid=ov)
        if held is not None:
            verify(ov=="1" and obs==held,"stalled_output_stable")
        if not storage:
            verify(not (input_fire and output_fire),"gemm_handshake_overlap")
            verify(not (input_fire and expected),"gemm_input_during_drain")
            if policy[0:2] == [0,0] and c<STIMULUS:
                if expected:
                    verify(ov=="1","gemm_no_stall_output_rate")
                else:
                    verify(ir=="1","gemm_no_stall_input_rate")
        if input_fire:
            accepted += 1
            if storage:
                distance = sum(abs(a-b) for a,b in zip(lanes(p,8),lanes(p>>64,8)))
                if distance <= (p>>144 & 2047):
                    expected.append((c, ((p>>128 & 65535)<<11) | distance))
            else:
                beats.append((lanes(p,4),lanes(p>>32,4)))
                if p>>64 & 1:
                    expected.extend((c,row) for row in reference_rows(beats))
                    beats.clear()
        if ov=="1":
            verify(bool(expected),"unexpected_output")
            if expected:
                ref_cycle,ref = expected[0]
                verify(obs==ref,"output_payload",expected=hex(ref),actual=observed)
                if output_fire:
                    latencies.append(c-ref_cycle)
                    expected.popleft()
        if output_fire:
            emitted += 1
        held = obs if ov=="1" and ore=="0" and obs is not None else None
        if c==STIMULUS+DRAIN-1:
            verify(not expected,"bounded_drain",outstanding=len(expected))
            verify(accepted>0 or not offered,"bounded_input_progress")
    return dict(slot=slot,cycles=len(rows),first_failure=first,failures=dict(errors),
                assertions=checked,inputs=accepted,outputs=emitted,resets=resets,
                max_response_cycles=max(latencies,default=None))


def evaluate(design, rtl, policy, seed):
    if isinstance(policy,dict):
        policy = policy["schedule"]
    if (not isinstance(policy,list) or len(policy)!=SLOTS or
            any(not isinstance(row,list) or len(row)!=4 or
                any(type(x)!=int or x not in range(3) for x in row) for row in policy)):
        raise ValueError("schedule must contain 8 lists of 4 integers from 0 to 2")
    rtl_bytes = rtl.read_bytes()
    product = compile_rtl(design,rtl,rtl_bytes)
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        stimulus_hash = write_inputs(tmp,design,policy,seed)
        result = subprocess.run(["vvp",str(product),
                                 f"+schedule={tmp/'schedule'}",f"+records={tmp/'records'}"],
                                capture_output=True,text=True,timeout=15,check=True)
    trace = [line for line in result.stdout.splitlines() if line.startswith("T ")]
    span = STIMULUS+DRAIN
    if len(trace)!=SLOTS*span:
        raise ValueError(f"simulator emitted {len(trace)} of {SLOTS*span} expected edges")
    slots = [check_slot(design,policy[i],i,trace[i*span:(i+1)*span]) for i in range(SLOTS)]
    failed = [s for s in slots if s["first_failure"] is not None]
    return dict(status="fail" if failed else "pass",design=design,seed=seed,policy=policy,
                rtl_sha256=digest(rtl_bytes),stimulus_sha256=stimulus_hash,
                trace_sha256=digest(("\n".join(trace)+"\n").encode()),
                stimulus_cycles=SLOTS*STIMULUS,drain_cycles=SLOTS*DRAIN,
                checked_cycles=len(trace),slots=slots,
                first_failure_slot=failed[0]["slot"] if failed else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design",required=True,choices=["storage_filter","gemm_tile"])
    parser.add_argument("--rtl",required=True,type=Path)
    parser.add_argument("--policy",required=True,help="JSON file, inline schedule list, or object with schedule")
    parser.add_argument("--seed",required=True,type=int)
    args = parser.parse_args()
    start = time.perf_counter()
    try:
        raw = args.policy.strip()
        value = raw if raw.startswith(("[","{")) else Path(raw).read_text()
        answer = evaluate(args.design,args.rtl,json.loads(value),args.seed)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        answer = dict(status="error",design=args.design,seed=args.seed,error=str(exc))
        if isinstance(exc,subprocess.CalledProcessError):
            answer["diagnostic"] = exc.stderr[-2000:]
    answer["wall_seconds"] = round(time.perf_counter()-start,6)
    print(json.dumps(answer,separators=(",",":")))
    return int(answer["status"]=="error")


if __name__=="__main__":
    sys.exit(main())
