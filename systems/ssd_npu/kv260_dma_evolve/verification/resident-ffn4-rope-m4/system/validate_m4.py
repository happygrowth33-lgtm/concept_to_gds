#!/usr/bin/env python3
"""Verify the pinned, normal-mode, full-chip M4 versus 45165b3 decoder replay.

Usage: python3 validate_m4.py CAMPAIGN [--sources-only] [--output FILE]
The baseline trace and previous audit utilities come from the same campaign.
"""
import argparse
import collections
import csv
import importlib.util
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

BASE = "45165b397e5f185daa53e842737ba80e8979da01"
M4 = "29b79f25c8cfccabf56875ad9622e35e278cac34"
BASE_RAW = "fc5057842883a687b62cc373a55b5210863904e39fee6d160f8c6738fd21c717"
OLD_RECEIPT = "79b6618f28160f59cd4455b0b494225456993f7f0c2dbdf148f8b1e753ffd2e1"
HARNESS = "designs/gemma_decoder/tb/ffn4/ffn_system.cpp"
SPEC = "designs/gemma_gqa_attention/spec.md"
ENDPOINT = "designs/gemma_attention_endpoint/rtl/gemma_attention_endpoint.sv"
GQA_NAMES = ["gemma_gqa_attention.sv", "gqa_lane.sv", "gqa_states.vh"]
RTL = [ENDPOINT, *["designs/gemma_gqa_attention/rtl/parallel/"+s for s in GQA_NAMES]]
COMPILED = {ENDPOINT, *["native/gqa/"+s for s in GQA_NAMES]}
sys.dont_write_bytecode = True

def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

def load(p):
    return json.loads(p.read_text())

def git(repo,*args):
    return subprocess.check_output(["git","-C",str(repo),*args])

def source_proof(base, top, runs, fixture, core):
    need,sha=core.need,core.sha
    wt=base/"attention-m4-integ-work"
    agy=base.parent/"kv260-attention-area-candidate"
    need(git(wt,"rev-parse",M4+"^").decode().strip()==BASE,"invalid M4 parent")
    need(set(git(wt,"diff","--name-only",BASE,M4).decode().splitlines())==set(RTL+[SPEC]),"unexpected M4 source delta")
    pins=load(top/"source-snapshot.json")
    need(set(pins)==set(RTL+[SPEC]),"source snapshot scope")
    for rel in pins:
        need(core.digest(git(wt,"show",M4+":"+rel))==sha(runs[1]/rel)==pins[rel]["sha256"],"archived candidate source")
    compiled=[]
    buildcmd=[]
    manifests=[]
    sourcesets=[]
    vers=[]
    toolchain=[]
    for run,rev in zip(runs,[BASE,M4]):
        need((run/"system-revision").read_text().strip()==rev,"simulator source revision")
        mpath=run/"native/source-manifest.json"
        m=load(mpath)
        relative={str(Path(p).relative_to(run)):h for p,h in m["hashes"].items()}
        need(all(sha(run/p)==v for p,v in relative.items()),"altered prepared source")
        compiled.append(relative)
        need(m["defines"]==["GQA_FOLDED_EXP","GQA_OUTPUT_LOOKAHEAD"],"production defines")
        m.pop("hashes")
        manifests.append(json.dumps(m,sort_keys=True).replace(str(run),"@RUN@"))
        sourcesets.append((run/"native/sources.f").read_text().replace(str(run),"@RUN@"))
        vf=(run/"obj/Vobserved_decoder__verFiles.dat").read_text().splitlines()
        vers.append(next(l.split("Report: ")[-1].split("R e p o r t: ")[-1] for l in (run/"build.log").read_text().splitlines() if "R e p o r t:" in l))
        toolchain.append(next(shlex.split(l)[-1] for l in vf if l.startswith("S ") and l.endswith('/bin/verilator_bin"')))
        rec=vf[1]
        args=shlex.split(shlex.split(rec)[1])
        path=Path(args[-1])
        need(path.as_posix().endswith(HARNESS) and path.read_bytes()==git(wt,"show",rev+":"+HARNESS)==(run/HARNESS).read_bytes(),"actual compiled simulator harness")
        buildcmd.append(" ".join(args[:-1]).replace(str(run),"@RUN@")+" @FROZEN_HARNESS@")
        need((run/"native/deck.hex").read_bytes()==(fixture/"deck.hex").read_bytes() and
             (run/"native/deck.vh").read_bytes()==(fixture/"deck.vh").read_bytes(),"ROM and deck include")
    need(vers[0]==vers[1] and toolchain[0]==toolchain[1],"Verilator toolchain mismatch")
    left,right=compiled
    need(left.keys()==right.keys() and {p for p in left if left[p]!=right[p]}==COMPILED,"compiled M4 delta")
    need(buildcmd[0]==buildcmd[1] and manifests[0]==manifests[1] and sourcesets[0]==sourcesets[1],"compiler or manifest settings changed")
    need(sha(runs[0]/"observed_decoder.sv")==sha(runs[1]/"observed_decoder.sv"),"observer change")
    need((runs[0]/"source-gate.json").read_bytes()==(runs[1]/"source-gate.json").read_bytes(),"FFN provider change")
    for name in ["deck.hex","deck.vh","deck.json","gelu_groups.hex","gelu_shapes.hex"]:
        need(sha(runs[0]/"native"/name)==sha(runs[1]/"native"/name),"ROM/LUT/read-only memory change")
    hierarchy_file=runs[1]/"obj/Vobserved_decoder___024root.h"
    hierarchy=hierarchy_file.read_text()
    lanes=sorted(set(re.findall(r"attention__DOT__core__DOT__lanes__BRA__(\d+)__KET____DOT__lane__DOT__gen_counter_mem",hierarchy)))
    need(lanes==["0","1","2","3"],"four physical counter-memory lane instances")
    # Synthesis is a separate AGY-owned job. Bind our prepared M4 sources to each of its staged source copies.
    maps={}
    for tag in ("yosys-attn-m4-4l-counter","yosys-fulltop-m4-4l-counter"):
        stage=agy/"runs"/tag/"stage"
        sig={}
        for rel in sorted(COMPILED):
            name=Path(rel).name
            files=list((stage/"include").glob(name)) if name.endswith(".vh") else list((stage/"rtl").glob("*_"+name))
            need(len(files)==1 and sha(files[0])==right[rel],"AGY mapping source changed: "+name)
            sig[rel]=right[rel]
        maps[tag]=sig
    argv=shlex.split((top/"candidate-process.txt").read_text())
    need(argv==[str(runs[1]/"obj/Vobserved_decoder"),str(fixture),"normal","400000000","striped",str(runs[1])],"wrong running program/arguments")
    return {"verilator_version":vers[0],"verilator_binary_sha256":sha(Path(toolchain[0])),"silicon_parent":BASE,"candidate":M4,"source_spec_sha256":pins[SPEC]["sha256"],
            "source_snapshot_sha256":sha(top/"source-snapshot.json"),"source_patch_sha256":core.digest(git(wt,"diff",BASE,M4,"--",*RTL)),
            "committed_candidate_rtl_sha256":{p:pins[p]["sha256"] for p in RTL},
            "compiled_input_count":len(left),"unchanged_compiled_input_hashes":len(left)-len(COMPILED),
            "four_changed_prepared_sources":{p:{"baseline":left[p],"m4":right[p]} for p in sorted(COMPILED)},
            "agy_mapping_stages_match":sorted(maps),"elaborated_counter_memory_lanes":list(map(int,lanes)),
            "elaboration_header_sha256":sha(hierarchy_file),"verilator_generate_options":buildcmd[0],
            "defines":["GQA_FOLDED_EXP","GQA_OUTPUT_LOOKAHEAD"],"real_ddr_harness_sha256":sha(runs[1]/HARNESS),
            "watched_full_chip_top_sha256":sha(runs[1]/"observed_decoder.sv"),"frozen_deck_sha256":sha(fixture/"deck.hex"),
            "candidate_process_witness_sha256":sha(top/"candidate-process.txt"),"frozen_model_sha256":load(fixture/"fixture.json")["model_sha256"]}

def validate(base,partial):
    top=base/"attention-m4-integ-run"
    fixture=base/"ffn4-exact-run/sys-fixture"
    oldgate=base/"board/ffn4-stalled-audit"
    core=module("m4_reused_trace_gate",oldgate/"validate.py")
    need,sha=core.need,core.sha
    need(sha(oldgate/"receipt.json")==OLD_RECEIPT,"baseline acceptance receipt pin")
    need(sha(oldgate/"validate.py")==load(oldgate/"receipt.json")["validator_sha256"],"reused checker source changed")
    runs=[base/"integ-ffn4-rope-run/sys-45165b3-normal",top/"sys-29b79f2-normal"]
    need(sha(runs[0]/"full.csv")==BASE_RAW,"baseline raw SHA")
    proof=source_proof(base,top,runs,fixture,core)
    need(sha(fixture/"fixture.json")==core.FIXTURE,"frozen fixture pin")
    fm=load(fixture/"fixture.json")
    for name,h in fm["fixture_files_sha256"].items():
        need(sha(fixture/name)==h,"fixture data "+name)
    for entry in fm["arenas"]:
        if entry["path"]:
            p=Path(entry["path"])
            need(p.stat().st_size==entry["bytes"] and sha(p)==entry["sha256"],"immutable arena contents "+entry["name"])
    report={"source_proof":proof,"validator_sha256":sha(Path(__file__)),"reused_validator_sha256":sha(oldgate/"validate.py"),
            "known_baseline_gate_sha256":OLD_RECEIPT,"fixture_sha256":core.FIXTURE,"experiment_contract_sha256":sha(top/"comparison-contract.txt")}
    if partial:
        report["result"]="SOURCE AND INPUTS PASS";return report
    scorer_path=base/"full-acceptance/systems/ssd_npu/kv260_full_acceptance/resident/score.py"
    need(sha(scorer_path)==core.SCORER,"scorer digest")
    score=module("m4_frozen_score",scorer_path)
    report["scorer_sha256"]=core.SCORER
    records=[tuple(map(int,l.split())) for l in (fixture/"expected.tsv").read_text().splitlines()]
    deck={x[:2]:x for x in records}
    need(len(deck)==len(records),"duplicate expected command")
    index=base/"full-runtime-data/a53-native/short.index.json"
    capture=index.with_name("short.proj.bin")
    need(sha(index)==core.INDEX and sha(capture)==core.CAPTURE,"native A53 capture digest")
    report.update(a53_index_sha256=core.INDEX,a53_capture_sha256=core.CAPTURE)
    jobs={(j["phase"],j["tensor"]):j for j in load(index)["jobs"]}
    blob=capture.read_bytes()
    audit=lambda raw:core.audit_trace(raw,deck,fixture,score)
    trace_data=[]
    labels=["baseline","m4"]
    scored={}
    for run,label in zip(runs,labels):
        need((run/"full.code").read_text().strip()=="0" and (run/"full.err").stat().st_size==0,"incomplete replay "+label)
        raw=(run/"full.csv").read_bytes()
        result,order,normalized=audit(raw)
        fin=(run/"ffn-in.bin").read_bytes()
        fout=(run/"ffn-out.bin").read_bytes()
        native=lambda a,b:core.native_order_bytes(blob,jobs,order,a,b)
        result["a53"]=native(fin,fout)
        result["sha256"]={p:sha(run/p) for p in ("full.csv","full.code","full.err","ffn-in.bin","ffn-out.bin","native/source-manifest.json","obj/Vobserved_decoder","source-gate.json","system-revision")}
        elapsed=[(int(r[1]),int(r[2]),int(r[3]),int(r[-1])) for r in csv.reader(raw.decode().splitlines()) if r[0]=="retire"]
        trace_data.append((normalized,fin,fout,elapsed))
        scored[label]=result
        if label=="m4":
            report["negative_controls_rejected"]=core.controls(raw,audit,native,fin,fout)
    left,right=trace_data
    need(left[:3]==right[:3],"ordered physical counts, FFN data, or tokens differ")
    need([x[:3] for x in left[3]]==[x[:3] for x in right[3]],"retirement position,pc,op change")
    delta=[{"position":a[0],"pc":a[1],"op":a[2],"baseline":a[3],"m4":b[3]} for a,b in zip(left[3],right[3]) if a[3]!=b[3]]
    rb,rm=scored["baseline"]["frozen_score"],scored["m4"]["frozen_score"]
    report["runs"]=scored
    report["comparison"]={"all_command_keys_hp_events_and_noncycle_data_equal":True,"raw_ffn_input_bytes_each":len(left[1]),"raw_ffn_output_bytes_each":len(left[2]),
                          "all_ffn_capture_bytes_equal":True,"raw_full_csv_byte_identical":scored["baseline"]["sha256"]["full.csv"]==scored["m4"]["sha256"]["full.csv"],
                          "changed_retirement_cycles":delta,"whole_request_cycle_delta":rm["cycles"]-rb["cycles"],
                          "cycles_by_op":{str(op):{"baseline":ct["cycles"],"m4":rm["engine"][op]["cycles"]} for op,ct in rb["engine"].items()},
                          "delivery_hex":load(fixture/"request.json")["expected_prefix_hex"]}
    report["scope"]="Full seven-position real-DDR decoder Verilator replay, six prompt IDs, two delivered tokens, nominal AXI. Excludes full 16-token rate measurement, board execution, implementation timing and bitstream qualification."
    report["result"]="PASS"
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("campaign", type=Path)
    p.add_argument("--sources-only",action="store_true")
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    receipt=json.dumps(validate(a.campaign.resolve(),a.sources_only),indent=2,sort_keys=True)+"\n"
    if a.output: a.output.write_text(receipt)
    else: print(receipt,end="")
