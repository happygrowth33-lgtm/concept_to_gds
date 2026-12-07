#!/usr/bin/env python3
"""Independent three-arm Gen1 or legacy three-worker board evidence replay."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

PROMPTS = ("short", "storage")
ARMS = ("native", "mmio", "dma")
OLD_ARMS = ("head", "prefill")
OUT_POSITIONS = {"short": 6, "storage": 28, "holdout": 19}


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def one_sha(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def schedule(legacy):
    arms = OLD_ARMS if legacy else ARMS
    qual_arm = arms[-1]
    expected = [(0, "short", qual_arm, True)]
    for r in range(1, 4 if legacy else 7):
        for i, prompt in enumerate(PROMPTS):
            if legacy:
                order = arms if (r+i)%2 else arms[::-1]
            else:
                shift = (r-1+i)%3
                arrangement = arms[shift:] + arms[:shift]
                order = arrangement[::-1] if r>=4 else arrangement
            expected.extend((r,prompt,arm,False) for arm in order)
    expected.extend((0,prompt,qual_arm,True) for prompt in ("storage","holdout"))
    expected.extend((0,"holdout",arm,False) for arm in arms)
    return expected


def parse_events(path, names):
    parsed = {name: [] for name in names}
    for line in path.read_text().splitlines():
        name, _, vals = line.partition(" ")
        if name not in parsed:
            continue
        pairs = [v.split("=", 1) for v in vals.split()]
        fields = dict(pairs)
        need(len(fields)==len(pairs), f"Duplicate telemetry counter in {name}")
        parsed[name].append({key: int(value) if value.lstrip("-").isdigit() else value
                             for key,value in fields.items()})
    return parsed


def check_return(log, launches, mode):
    returns = log["PFL_RETURN"]
    need(len(returns)==len(launches), "Missing or surplus PFL_RETURN events")
    for row, tile in zip(returns, launches, strict=True):
        b = tile["batch"]
        compact_bytes = 4096*b*8
        need((row["transport"],row["first"],row["batch"]) == (mode,tile["first"],b),
             "PFL_RETURN mode/tile mismatch")
        need(tile["result_bytes"]==compact_bytes and row["write_fault"]==0,
             "DMA result length differs or has a write fault")
        need(all(row[k]>=0 for k in ("out_copy_ns","init_ns","input_prep_ns","input_cpu_ns")),
             "Invalid hardware transport timings")
        pio_words = compact_bytes//4 if mode=="mmio" else 0
        need(row["pio_words"]==tile["result_words"]==pio_words, "False result PIO count")
        if mode=="dma":
            need(row["write_bytes"]==compact_bytes and
                 (compact_bytes+255)//256 <= row["b_responses"] <= compact_bytes//16,
                 "DDR writeback count or B-response mismatch")
        else:
            need((row["write_bytes"],row["b_responses"])==(0,0), "Unexpected DDR result writes in MMIO mode")


def check_active_pfl(raw, sequence, log, mode, n, verify, ref_hz):
    launches, apply = (raw[name] for name in ("PFL_LAUNCH","PFL_APPLY"))
    offsets = list(range(0,n,8))
    need(sequence==["PFL_LAUNCH"]*len(offsets)+["PFL_APPLY"]*2,
         "CPU fallback, wrong tile count, or output apply before launch")
    need({a["role"] for a in apply}=={"gate","up"} and [a["same_pair"] for a in apply]==[0,1],
         "Both projections must share one result in gate/up pair")
    need(all((a["positions"],a["returned"],a["native_skipped"],a["dst_stride"])==(n,2048*n,1,8192)
             and a["act_stride"]>=2560 and a["act_stride"]%4==0 for a in apply) and
         len({a["act_stride"] for a in apply})==1, "Wrong bound output tensors or strides")
    for tile, start in zip(launches, offsets, strict=True):
        b = min(8,n-start)
        size = 4096*b
        beats = 174080+43*b
        need((tile["backend"],tile["first"],tile["batch"],tile["rows"],tile["outputs"],
              tile["checked"],tile["flags"])==("physical",start,b,4096,size,size if verify else 0,0),
             "Wrong device tile geometry, flags, or verification mode")
        need((tile["bytes"],tile["act_beats"],tile["weight_beats"])==(16*beats,43*b,174080),
             "Wrong input DMA beat accounting")
        need(tile["cycles"]>=beats and tile["device_ns"]>0 and tile["return_ns"]>=0
             and tile["device_ns"]+tile["return_ns"]<=tile["kernel_ns"]<=tile["ioctl_ns"]<=tile["submit_ns"],
             "Faulty FPGA/CPU timing windows")
        need(tile["cycles"]*1e9/(ref_hz*1.25)<=1.005*tile["device_ns"],
             "Fabric cycle count does not fit host command time")
        need((tile["audit_ns"]>0)==verify, "Expected shadow oracle only when qualifying")
    check_return(log, launches, mode)
    roles = log["PFL_ROLE_TIME"]
    need([row["role"] for row in roles] == [row["role"] for row in apply] and
         all(row["positions"] == n and 0 < row["publish_ns"] <= row["wall_ns"] for row in roles),
         "PFL role wall time or destination copy missing")
    need(all(0 < row["out_copy_ns"] <= tile["kernel_ns"]-tile["device_ns"]-tile["return_ns"]
             for row,tile in zip(log["PFL_RETURN"],launches,strict=True)),
         "CPU copy is not inside the successful ioctl")


def check_noise(noise):
    busy = noise["busy_fraction"]
    expected = {f"cpu{i}" for i in range(4)}
    need(set(busy) == expected and noise["interval_s"] >= 0.75
         and all(0 <= value <= 1 for value in busy.values()), "Missing or invalid CPU activity window")
    raw = "before" in noise and "after" in noise
    if raw:
        need(set(noise["before"]) == set(noise["after"]) == expected, "Missing CPU tick sources")
        for cpu in expected:
            a, b = noise["before"][cpu], noise["after"][cpu]
            total, idle = b[0]-a[0], b[1]-a[1]
            need(total > 0 and 0 <= idle <= total and math.isclose(busy[cpu], (total-idle)/total),
                 "CPU tick window does not reproduce busy fraction")
    selected = [busy[f"cpu{i}"] for i in range(3)]
    core = sum(selected)
    quiet = core <= 0.15 and max(selected) <= 0.15
    need(math.isclose(core, noise["busy_cores_0_2"]) and quiet == noise["quiet"],
         "CPU noise label disagrees with predeclared quiet threshold")
    return core, quiet, raw


def check_fixtures(file):
    rows = [json.loads(line) for line in file.read_text().splitlines()]
    frozen = (("signed_b1",5,1),("signed_b3",4,3),("storage_layer0_b8",5,8))
    for observed, (case, r, b) in zip(rows, frozen, strict=True):
        n = r*b
        need((observed["fixture"],observed["rows"],observed["batch"],observed["gold_scores"],
              observed["mmio_words"],observed["dma_write_bytes"],observed["dma_pio_words"],observed["match"]) ==
             (case,r,b,n,2*n,8*n,0,True), "Physical signed fixture mode/count mismatch")
        need(((n+1)//2+15)//16 <= observed["b_responses"] <= (n+1)//2, "Fixture B response error")
    return {"fixtures": len(rows), "matched_words_per_arm": sum(row["gold_scores"] for row in rows)}


def check_restore(path, states):
    content = path.read_text().splitlines()
    require_lines = ["Loading verified khh", "Loading verified pfl1", "Starting rollback after",
                     "Restored k26-starter-kits.bit.bin, benchmark/deployment exit=0"]
    where = [[i for i, line in enumerate(content) if signature in line] for signature in require_lines]
    need(all(len(found)==1 for found in where) and sorted(where)==where, "No single complete restore path")
    observed = [json.loads(line) for line in content[where[2][0]:where[3][0]] if line.startswith("{")]
    need(observed == [states[(name,"end")] for name in ("head","prefill")],
         "Restore device states differ from completed trial")
    return {"starter":"k26-starter-kits.bit.bin", "both_engines_drained":True}

def group(rows):
    elapsed = sum(row["elapsed_s"] for row in rows)
    ttft = sum(row["ttft_s"] for row in rows)
    tiles = [tile for row in rows for tile in row["pfl_launch"]]
    returns = [ev for row in rows for ev in row["raw_returns"]]
    return {"app_tokens_s": len(rows)*16/elapsed, "decode_tokens_s": len(rows)*15/(elapsed-ttft),
            "prefill_s":sum(row["prefill_s"] for row in rows), "ttft_s":ttft,
            "fabric_cycles":sum(tile["cycles"] for tile in tiles), "ax_input_bytes":sum(tile["bytes"] for tile in tiles),
            "return_payload_bytes":sum(tile["result_bytes"] for tile in tiles),
            "result_pio_words":sum(tile["result_words"] for tile in tiles),
            "write_bytes":sum(ev["write_bytes"] for ev in returns),
            "b_responses":sum(ev["b_responses"] for ev in returns),
            "command_ns":sum(tile["device_ns"] for tile in tiles),
            "return_window_ns":sum(tile["return_ns"] for tile in tiles),
            "submit_ns":sum(tile["submit_ns"] for tile in tiles),
            "software_copy_ns":sum(ev["out_copy_ns"] for ev in returns)}


def traces(args, model_dir, qualifiers):
    from check_trace import audit
    from numeric import ROW_BYTES, ROWS, WEIGHT_OFFSETS, unpack
    weights = []
    need(one_sha(args.gguf)==args.model_sha, "Wrong frozen Gemma model")
    with args.gguf.open("rb") as gguf:
        for role in ("gate","up"):
            gguf.seek(WEIGHT_OFFSETS[role])
            for _ in range(ROWS):
                weights.append(unpack(gguf.read(ROW_BYTES)))
    report = {}
    for prompt, label in qualifiers.items():
        options = (model_dir/f"{prompt}.trace",model_dir/f"{label}.trace")
        have = [path for path in options if path.is_file()]
        need(len(have)==1, f"Missing or ambiguous board Q40 qualifier for {prompt}")
        result = audit(have[0], weights, OUT_POSITIONS[prompt])
        if prompt!="holdout":
            prior = {"short":"0506822109bc88bdc277a95582a57e46a92dd4f07101fa0ac73ae8a257b4af27",
                     "storage":"01bab644abf1808188772ffe6ce6160c5c9f642e3e41693a26de7d3cce7c825a"}
            need(result["activation_q8_sha256"]==prior[prompt], "Frozen activation input mismatch")
        report[prompt] = result
    return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument("board_evidence",type=Path)
    p.add_argument("runner",type=Path)
    p.add_argument("oracle_short_storage",type=Path)
    p.add_argument("oracle_holdout",type=Path)
    p.add_argument("previous_review",type=Path)
    p.add_argument("gguf",type=Path)
    p.add_argument("--firmware-sha",required=True)
    p.add_argument("--legacy",action="store_true",help="Old image with original MMIO versus native, three workers")
    p.add_argument("--deployment-log",type=Path,help="Exact Gen1 root wrapper transcript with completed restoration")
    args=p.parse_args()
    sys.path.insert(0,str(args.previous_review))
    from check_run import (audit_lines,check_head,check_pfl,head_reports_equal,json_lines,
                           parse_time,read_json)
    from numeric import MODEL_SHA
    args.model_sha=MODEL_SHA
    board=args.board_evidence
    model_dir=board/"model"
    meta=read_json(model_dir/"manifest.json")
    need(meta["model_sha256"]==MODEL_SHA and meta["firmware_sha256"]==args.firmware_sha
         and str(meta["cpu_khz"])=="1333333", "Physical identity, model, or CPU frequency mismatch")
    sw=meta["software"]
    sources = [args.runner,args.oracle_short_storage,args.oracle_holdout]
    if not args.legacy:
        sources.append(args.runner.with_name("noise.py"))
    for file in sources:
        values=[v for k,v in sw.items() if k.endswith("/"+file.name)]
        need(values==[one_sha(file)],f"Evidence hash mismatch for {file.name}")
    restorations={}
    for dev in ("head","prefill"):
        for when in ("start","end"):
            stamp=read_json(board/f"{dev}-{when}.json")
            need((stamp["quiescent"],stamp["pending"],stamp["status"])==(1,0,0 if when=="start" else 2),
                 "Expected idle non-pending state for both devices")
            restorations[(dev,when)]=stamp
    all_ref_hz={v["pl0_ref_hz"] for v in restorations.values()}
    need(len(all_ref_hz)==1 and next(iter(all_ref_hz))>0,"Unstable shared PS reference")
    ref_hz=next(iter(all_ref_hz))
    if not args.legacy:
        need(args.deployment_log is not None, "Gen1 acceptance requires the root deployment log")
        restore=check_restore(args.deployment_log,restorations)
        device_fixtures=check_fixtures(board/"prefill-fixtures.jsonl")

    oracle=read_json(args.oracle_short_storage)["prompts"] | {"holdout":read_json(args.oracle_holdout)}
    rows=json_lines(model_dir/"runs.jsonl")
    expected=schedule(args.legacy)
    observed=[(v["round"],v["prompt"],v["arm"],v["verified"]) for v in rows]
    need(observed==expected,"Unfrozen schedule, duplicate, or missing physical trials")
    begin=parse_time(meta["begin"])
    end=parse_time(meta["end"])
    qualifiers={}
    running={}
    total_certs=0
    board_activity=[]
    for case,(rnd,prompt,arm,qual) in zip(rows,expected,strict=True):
        label=f"{rnd}-{prompt}-{arm}" + ("-qualify" if qual else "")
        path=model_dir/(label+".stderr")
        output=read_json(path.with_suffix(".json"))
        need(all(case[k]==v for k,v in output.items()), f"Raw stdout != normalized evidence: {label}")
        chron=(parse_time(case["started_at"]),parse_time(case["finished_at"]))
        need(begin<=chron[0]<chron[1]<=end, f"Invalid execution intervals: {label}")
        begin=chron[1]
        needed=oracle[prompt]["response"]
        n=OUT_POSITIONS[prompt]
        times=(output["prefill_s"],output["ttft_s"],output["elapsed_s"])
        need(all(map(math.isfinite,times)) and 0<times[0]<=times[1]<times[2] and
             len(output["prompt_ids"])==n and output["prompt_ids"][0]==2 and len(output["output_ids"])==16
             and not output["eog"] and output["prompt_ids"][1:]+output["output_ids"]==needed["context"]
             and bytes.fromhex(output["delivered_hex"])==needed["response"].encode(),
             f"Wrong application tracks or output: {label}")
        aux=parse_events(path,("PFL_RETURN","PFL_ROLE_TIME","GEMMA_POOL","GEMMA_POOL_WORKER"))
        workers=aux["GEMMA_POOL_WORKER"]
        need(output["threads"]==3 and
             aux["GEMMA_POOL"]==[{"mode":"pinned","members":3,"poll":0,"checked":3}] and
             sorted(w["cpus"] for w in workers)==[0,1,2] and sum(w["main"] for w in workers)==1,
             f"CPU placement changed: {label}")
        raw,seq,decisions=audit_lines(path)
        need(not any(check_head(raw,decisions,output).values()), f"Head fallback recorded: {label}")
        need(head_reports_equal(case,decisions,raw), f"Normalized head telemetry disagrees: {label}")
        total_certs+=len(decisions)
        for field,mark in (("pfl_launch","PFL_LAUNCH"),("pfl_apply","PFL_APPLY"),("pfl_native","PFL_NATIVE")):
            need(case[field]==raw[mark],f"Normalized PFL telemetry disagrees: {label}")
        if not args.legacy:
            need(case["pfl_return"]==aux["PFL_RETURN"] and case["pfl_roles"]==aux["PFL_ROLE_TIME"],
                 "Raw return or role telemetry differs from normalized output")
            if not qual and rnd>0:
                board_activity.append(check_noise(case["host_before"]))
        if args.legacy:
            check_pfl(raw,seq,n,arm=="prefill",qual,ref_hz)
        elif arm=="native":
            check_pfl(raw,seq,n,False,False,ref_hz)
            need(not (aux["PFL_RETURN"] or aux["PFL_ROLE_TIME"]),
                 "Native arm reports FPGA FFN result")
        else:
            check_active_pfl(raw,seq,aux,arm,n,qual,ref_hz)
        if qual:
            qualifiers[prompt]=label
        else:
            running[(rnd,prompt,arm)]={**case,"raw_returns":aux["PFL_RETURN"]}
    report={}
    arms=OLD_ARMS if args.legacy else ARMS
    rounds=range(1,4 if args.legacy else 7)
    ref_arm=arms[-1]
    results=[{"round":r,**{arm:group([running[(r,pr,arm)] for pr in PROMPTS]) for arm in arms}} for r in rounds]
    rate_by_arm={arm:statistics.median(row[arm]["app_tokens_s"] for row in results) for arm in arms}
    for attempted in arms[:-1]:
        gains=[row[ref_arm]["app_tokens_s"]/row[attempted]["app_tokens_s"]-1 for row in results]
        report[attempted]={"per_round":gains,"paired_median":statistics.median(gains),
                           "positive_pairs":sum(v>0 for v in gains),
                           "rate_gate":min(gains)>0 and statistics.median(gains)>=0.03}
    best_control=max(arms[:-1],key=rate_by_arm.__getitem__)
    holdout={arm:group([running[(0,"holdout",arm)]]) for arm in arms}
    target_activity={}
    if not args.legacy:
        target_activity={"activity":{"quiet":all(w[1] for w in board_activity),
                                     "quiet_requests":sum(w[1] for w in board_activity),
                                     "requests":len(board_activity),
                                     "max_pre_request_core_equiv":max(w[0] for w in board_activity),
                                     "raw_tick_windows":sum(w[2] for w in board_activity)},
                         "physical_fixtures":device_fixtures, "restoration":restore}
    print(json.dumps({**target_activity, "phase":"old_three_worker" if args.legacy else "gen1_matched_three_arm",
                      "runs":len(rows),"head_certificates":total_certs,
                      "firmware_sha256":args.firmware_sha,"acquisition_sha256":one_sha(args.runner),
                      "pl0_reference_hz":ref_hz,"rounds":results,"median_tokens_s":rate_by_arm,
                      "paired_target_arm":ref_arm,"paired_per_control":report,
                      "highest_rate_control":best_control,"rate_criterion":report[best_control]["rate_gate"],
                      "holdout":holdout,"verified_traces":traces(args,model_dir,qualifiers)},indent=2))


if __name__=="__main__":
    main()
