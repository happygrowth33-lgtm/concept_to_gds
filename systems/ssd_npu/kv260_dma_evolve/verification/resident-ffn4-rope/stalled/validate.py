#!/usr/bin/env python3
"""Independently score both completed FFN4/RoPE system captures. Python 3.11+."""
import argparse
import collections
import csv
import hashlib
import importlib.util
import json
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REV = ("45165b397e5f185daa53e842737ba80e8979da01", "ae6d3331c0f4480ba0b29e4069c798142eb963b7")
SCORER = "57f02df89468ae1b706170a8806ad3aac022c8e5729d7e5ee9123478b86e0771"
FIXTURE = "260576501cd6488712a5e7fd82087fe8f07b51ad828de766c871f2800a01d501"
INDEX = "db18abc5b35430e7fa8eaa7bfc738dd688c10bc97e185fee459a11179ad8b350"
CAPTURE = "395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2"
PAIR_SV = "designs/gemma_resident_head/rtl/gemma_ffn_pairs.sv"

def need(ok, msg):
    if not ok:
        raise ValueError(msg)

def digest(b):
    return hashlib.sha256(b).hexdigest()

def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def native_order_bytes(blob, jobs, order, fin, fout):
    need(len(fin) == 126*688 and len(fout) == 126*2560, "FFN capture length")
    skipped = []
    for i, (pos, layer) in enumerate(order):
        phase = "prefill" if pos < 6 else "decode"
        def job(role):
            return jobs[(phase, f"blk.{layer}.ffn_{role}.weight")]
        gate, up, down = [job(r) for r in ("gate", "up", "down")]
        batch = gate["batch"]
        need(batch == up["batch"] == down["batch"], "A53 batch")
        if phase == "prefill" and batch == 1 and pos != 5:
            skipped.append([pos,layer])
            continue
        t = pos if phase == "prefill" and batch == 6 else 0
        for j, field, size, observed in ((gate, "input", 680, fin[i*688:i*688+680]),
                                         (up, "input", 680, fin[i*688:i*688+680]),
                                         (down, "native_f32", 2560, fout[i*2560:(i+1)*2560])):
            start = j[field+"_offset"]
            n = j[field+"_bytes"]
            all_tokens = blob[start:start+n]
            need(0 <= t < batch and n == size*batch and len(all_tokens)==n and
                 digest(all_tokens) == j[field+"_sha256"], "A53 index record integrity")
            need(observed == all_tokens[size*t:size*(t+1)], f"A53 {field} data differs at {pos},{layer}")
    need(skipped == [[i,17] for i in range(5)], "A53 unavailable positions")
    return {"cases": len(order)-len(skipped), "input_bytes": 121*680,
            "output_bytes": 121*2560, "unavailable_position_layer": skipped,
            "padding_bytes_per_input_excluded_from_A53_comparison": 8}

def audit_trace(raw, deck, fixture, scorer):
    order, cycles, kept, normalized = [], [], [], []
    pending, ports = None, {}
    kinds = collections.Counter()
    for rawline in raw.splitlines(keepends=True):
        fields, = csv.reader([rawline.decode("ascii")])
        kind, *rest = fields
        row = tuple(map(int,rest))
        kinds[kind] += 1
        if pending is not None:
            need(kind == "ffn", "missing adjacent FFN ledger")
        if kind == "ffn":
            need(pending is not None, "unmatched FFN ledger")
            pos, pc, layer, latency = row[:4]
            need(row[:4] == pending, "FFN key/layer/cycles disagree with retirement")
            expected_streams = (348160,)*12+(688,0,0,0)+(0,)*4
            need(row[4:] == expected_streams, "FFN per-stream bytes")
            order.append((pos,layer))
            cycles.append(latency)
            pending = None
            normalized.append((kind,row[:3]+row[4:]))
            continue
        kept.append(rawline)
        if kind == "port":
            need(len(row)==7 and row[:3] not in ports, "duplicate/malformed port")
            ports[row[:3]] = row[3:]
        if kind == "retire":
            pos, pc, op, lr, lw, rd, wr, ar, b, lat = row
            need(all(k[:2]==(pos,pc) for k in ports), "port misalignment")
            if op == 17:
                desc = deck[pos,pc]
                need(desc[2]==17 and desc[9]!=0 and desc[11:13] == (lr,lw), "FFN descriptor")
                need((rd,wr,ar,b)==(4178608,2560,16323,10), "FFN retirement totals")
                for lane in range(4):
                    hp = (1045168,2560,4083,10) if lane==0 else (1044480,0,4080,0)
                    need(ports.get((pos,pc,lane))==hp, "FFN per-port read/write ledger")
                pending = (pos,pc,desc[3],lat)
            ports.clear()
        normalized.append((kind, row[:-1] if kind in ("retire","summary") else row))
    need(pending is None and not ports, "unfinished FFN or HP records")
    need(order == [(p,l) for p in range(7) for l in range(18)], "FFN position/layer order")
    # Preserve every original non-FFN record, including unknown or malformed event types.
    wire = b"".join(kept)
    result = {}
    if scorer is not None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"scorer.csv"
            path.write_bytes(wire)
            result = scorer.check(fixture, path, "full")
    return {"frozen_score": result, "row_counts": dict(kinds), "scorer_input_sha256": digest(wire),
            "ffn_cycles": {"total":sum(cycles),"min":min(cycles),"max":max(cycles)},
            "retired_token_ids": [r[1] for k,r in normalized if k=="ddr_token"],
            "published_token_ids": [r[1] for k,r in normalized if k=="token"]}, order, normalized

def audit_sources(repo, runs):
    def git(*args):
        return subprocess.check_output(["git","-C",str(repo),*args])
    changed = git("diff","--name-only",*REV).decode().splitlines()
    need([s for s in changed if "rtl" in Path(s).parts]==[PAIR_SV],"unexpected additional RTL changes")
    source = [git("show", rev+":"+PAIR_SV) for rev in REV]
    # Deleting exactly one enclosed FORMAL-only addition must restore every original byte.
    stripped, count = re.subn(rb"(?m)^`ifdef FORMAL\n(?:[^`\n]*\n)+^`endif\n", b"",source[1])
    need(count==1 and stripped==source[0],"unguarded RTL source change")
    manifests = []
    harness = "designs/gemma_decoder/tb/ffn4/ffn_system.cpp"
    for run,rev,sv in zip(runs,REV,source,strict=True):
        need((run/"system-revision").read_text().strip()==rev and (run/PAIR_SV).read_bytes()==sv,"compiled source revision")
        m=json.loads((run/"native/source-manifest.json").read_text())
        need("FORMAL" not in m["defines"] and "FORMAL" not in (run/"native/sources.f").read_text() and
             "FORMAL" not in (run/"obj/Vobserved_decoder__verFiles.dat").read_text().splitlines()[1], "FORMAL enabled in replay")
        recorded_command=(run/"obj/Vobserved_decoder__verFiles.dat").read_text().splitlines()[1]
        actual_harness=Path(shlex.split(shlex.split(recorded_command)[1])[-1])
        need(actual_harness==repo/harness and actual_harness.read_bytes()==(run/harness).read_bytes()==git("show",rev+":"+harness),
             "compiled harness provenance")
        h={}
        for name, value in m["hashes"].items():
            rel=Path(name).relative_to(run)
            need(sha(run/rel)==value, "manifest source digest")
            h[str(rel)] = value
        manifests.append(h)
    left, right = manifests
    need(left.keys()==right.keys() and [k for k in left if left[k]!=right[k]]==[PAIR_SV],"compiled source-set changed")
    need(runs[0].joinpath("native/sources.f").read_text().replace(str(runs[0]),"RUN")==runs[1].joinpath("native/sources.f").read_text().replace(str(runs[1]),"RUN"),"compile inputs/flags changed")
    need(sha(runs[0]/"observed_decoder.sv")==sha(runs[1]/"observed_decoder.sv"),"observed top changed")
    return {"revisions": REV, "changed_paths_under_rtl":[PAIR_SV],"git_diff_sha256":digest(git("diff",*REV)),
            "rtl_sha256_before_after":[digest(s) for s in source],"post_guard_removal_sha256":digest(stripped),
            "compiled_harness_sha256":sha(repo/harness),
            "compiled_manifest_source_files":len(left), "formal_defined_in_either_build":False,
            "other_changed_paths_outside_rtl":[s for s in changed if s!=PAIR_SV]}

def controls(raw, audit, native_fn, fin, fout):
    cases={}
    def rejected(case, expected, fn):
        try:
            fn()
        except ValueError as exc:
            need(expected in str(exc),f"negative control {case} unexpected error: {exc}")
            cases[case]=str(exc)
            return
        raise ValueError("undetected mutation: "+case)
    def change(rowtype, col, delta):
        lines=raw.splitlines(keepends=True)
        i=next(i for i,s in enumerate(lines) if s.startswith(rowtype))
        fields=lines[i].rstrip().split(b",")
        fields[col]=str(int(fields[col])+delta).encode()
        lines[i]=b",".join(fields)+b"\n"
        return b"".join(lines)
    rejected("phase_count", "per-stream", lambda:audit(change(b"ffn,",5,16)))
    rejected("activation_port", "per-stream", lambda:audit(change(b"ffn,",18,16)))
    rejected("ffn_retire_latency", "key/layer/cycles", lambda:audit(change(b"ffn,",4,1)))
    rejected("ffn_output_port", "per-port", lambda:audit(change(b"port,0,30,0,",5,-16)))
    rejected("ffn_missing", "missing adjacent", lambda:audit(re.sub(rb"(?m)^ffn,[^\n]+\n",b"",raw,count=1)))
    rejected("unknown_original_event", "Unknown or user-provided", lambda:audit(raw+b"fabricated,1\n"))
    rejected("retire_order","Incorrect retirement", lambda:audit(change(b"retire,",2,1)))
    rejected("token_id","tokens differ", lambda:audit(change(b"token,",2,1)))
    rejected("input_bit","A53 input", lambda:native_fn(bytes([fin[0]^1])+fin[1:],fout))
    rejected("output_bit","A53 native_f32", lambda:native_fn(fin,bytes([fout[0]^1])+fout[1:]))
    return cases

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("campaign", type=Path, help="kv260-gemma-dma-evolve directory")
    ap.add_argument("--output", type=Path)
    args=ap.parse_args()
    base=args.campaign.resolve()
    fixture=base/"ffn4-exact-run/sys-fixture"
    fpin=fixture/"fixture.json"
    need(sha(fpin)==FIXTURE,"frozen fixture pin")
    fm=json.loads(fpin.read_text())
    for name, value in fm["fixture_files_sha256"].items():
        need(sha(fixture/name)==value,"fixture input digest "+name)
    for a in fm["arenas"]:
        if a["path"] is not None:
            p=Path(a["path"])
            need(p.stat().st_size==a["bytes"] and sha(p)==a["sha256"],"immutable input arena "+a["name"])
    scorer_path=base/"full-acceptance/systems/ssd_npu/kv260_full_acceptance/resident/score.py"
    need(sha(scorer_path)==SCORER,"frozen scorer pin")
    spec=importlib.util.spec_from_file_location("frozen_score",scorer_path)
    scorer=importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode=True
    spec.loader.exec_module(scorer)
    index=base/"full-runtime-data/a53-native/short.index.json"
    cap=index.with_name("short.proj.bin")
    need(sha(index)==INDEX and sha(cap)==CAPTURE,"frozen native capture pin")
    records=json.loads(index.read_text())["jobs"]
    jobs={(j["phase"],j["tensor"]):j for j in records}
    need(len(jobs)==len(records),"duplicate native jobs")
    blob=cap.read_bytes()
    deck={}
    for line in (fixture/"expected.tsv").read_text().splitlines():
        row=tuple(map(int,line.split()))
        need(row[:2] not in deck,"duplicate expected command")
        deck[row[:2]]=row
    runroot=base/"integ-ffn4-rope-run"
    runs=[runroot/("sys-"+r[:7]+"-"+mode) for r,mode in zip(REV,("normal","stalls"))]
    report={"scope":"Seven positions of the six-token frozen request, first two generated tokens. Verilator with nominal and deterministic stalled AXI timing.",
            "fixture_sha256":FIXTURE,"fixture_inventory_files":len(fm["fixture_files_sha256"]),"scorer_sha256":SCORER,
            "a53_index_sha256":INDEX,"a53_capture_sha256":CAPTURE,"source_equivalence":audit_sources(base/"integ-ffn4-rope",runs),
            "validator_sha256":sha(Path(__file__)),"runs":{}}
    comparisons=[]
    audit=lambda data:audit_trace(data,deck,fixture,scorer)
    for mode,run in zip(("normal","stalls"),runs):
        need((run/"full.code").read_text().strip()=="0" and not (run/"full.err").read_bytes(), "unclean or unfinished run")
        raw=(run/"full.csv").read_bytes()
        scored, order, normalized=audit(raw)
        fin,fout=[(run/n).read_bytes() for n in ("ffn-in.bin","ffn-out.bin")]
        native_fn=lambda a,b:native_order_bytes(blob,jobs,order,a,b)
        scored["a53"]=native_fn(fin,fout)
        scored["sha256"]={n:sha(run/n) for n in ("full.csv","full.code","full.err","ffn-in.bin","ffn-out.bin","observed_decoder.sv","system-revision","source-gate.json","native/source-manifest.json","obj/Vobserved_decoder","designs/gemma_decoder/tb/ffn4/ffn_system.cpp")}
        report["runs"][mode]=scored
        comparisons.append((normalized,fin,fout))
        if mode=="stalls":
            report["negative_controls_rejected"]=controls(raw,audit,native_fn,fin,fout)
    need(comparisons[0]==comparisons[1],"normal and stalled payloads or ordered trace events differ")
    n,s=report["runs"].values()
    request=json.loads((fixture/"request.json").read_text())
    delivery=bytes.fromhex(request["expected_prefix_hex"])
    need(s["frozen_score"]["cycles"] > n["frozen_score"]["cycles"] and s["ffn_cycles"]["min"] > n["ffn_cycles"]["max"],
         "stalled timing profile did not extend the request and every FFN")
    report["comparison"]={"all_ordered_events_equal_excluding_elapsed_cycles":True, "all_126_raw_inputs_and_outputs_equal":True,
                          "raw_input_bytes_each":126*688,"raw_output_bytes_each":126*2560,"delivery_hex":delivery.hex(),
                          "delivery_text":delivery.decode(),"ffn_phase_read_bytes_per_HP_each_matrix":348160,
                          "ffn_reads_activation_by_hp":[688,0,0,0],"ffn_writes_by_hp":[2560,0,0,0],
                          "request_cycle_delta":s["frozen_score"]["cycles"]-n["frozen_score"]["cycles"],
                          "ffn_cycle_delta":s["ffn_cycles"]["total"]-n["ffn_cycles"]["total"]}
    proc=HERE/"stalled-process.txt"
    if proc.exists():
        argv=shlex.split(proc.read_text())
        need(len(argv)==6 and Path(argv[0])==runs[1]/"obj/Vobserved_decoder" and Path(argv[1])==fixture and
             argv[2:] == ["stalls","400000000","striped",str(runs[1])], "stalled process invocation differs")
        report["live_invocation_witness"]={"file":proc.name,"sha256":sha(proc),"mode":"stalls","ffn_layout":"striped","cycle_limit":400000000}
    report["result"]="PASS"
    data=json.dumps(report,indent=2,sort_keys=True)+"\n"
    if args.output:
        args.output.write_text(data)
    else:
        print(data,end="")
if __name__=="__main__":
    main()
