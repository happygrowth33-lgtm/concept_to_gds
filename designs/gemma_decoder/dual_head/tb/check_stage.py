#!/usr/bin/env python3
"""Prepare two candidate stages, exercise BD/constraint Tcl, and elaborate the actual resident tops offline."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

TB=Path(__file__).resolve().parent
DUAL=TB.parent

def run(cmd,output,expected=""):
    with output.open("w") as f:
        r=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT)
    log=output.read_text()
    if expected:
        if not r.returncode or expected not in log:raise RuntimeError(f"Missing expected rejection in {output}")
    elif r.returncode:raise RuntimeError(f"Failed: {output}")

def lint(stage,stub,out,dual):
    rtl=sorted(p for p in (stage/"rtl").iterdir() if p.suffix in (".sv",".v"))
    # Exercise current default decoder source in the frozen scalar board wrapper.
    if not dual:rtl=[DUAL.parent/"rtl/gemma_decoder_kv260.sv" if p.name.endswith("_gemma_decoder_kv260.sv") else p for p in rtl]
    flags=["+define+GEMMA_DUAL_HEAD"] if dual else []
    run(["verilator","--lint-only","-Wno-fatal","--top-module","gemma_resident_top","+define+GQA_FOLDED_EXP",
         "+define+GQA_OUTPUT_LOOKAHEAD",*flags,"-I"+str(stage/"include"),*rtl,stub],out)
    assert "%Error" not in out.read_text()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("frozen_stage",type=Path);ap.add_argument("scalar_stub",type=Path);ap.add_argument("build",type=Path)
    args=ap.parse_args()
    frozen,stub,out=map(Path.resolve,(args.frozen_stage,args.scalar_stub,args.build))
    out.mkdir()
    s=stub.read_text()
    anchor="module gemma_resident_wrapper("
    if s.count(anchor)!=1:raise ValueError("Unexpected scalar stub")
    newstub=out/"dual_ps_interface_fixture.v"
    newstub.write_text(s.replace(anchor,anchor+"\n    output wire head_clk,\n    output wire head_resetn,"))
    lint(frozen,stub,out/"scalar-lint.log",False)
    expected_bd={"valid":"","same_leaf":"same BD net","hp_ps":"same BD net","hp_reset":"same BD net","csr_clk":"same BD net",
                 "hp_iface":"Incorrect AXI link","csrbundle":"Wrong ASSOCIATED_BUSIF","split_reset":"same BD net"}
    expected_xdc={"valid":"","legitimate_mode":"","user_disabled":"Unreviewed inactive","stale_receipt":"Stale or mis-scoped",
                  "wrong_mode":"Primitive mode receipt mismatch","no_receipt":"Unreviewed inactive","missing":"Wrong width","replica":"Wrong width","misindexed":"Renamed or duplicate",
                  "wrong_driver":"Unexpected producer","masked":"No active timing path","shadowed":"Expected 5.0ns",
                  "external_producer":"Unexpected producer","extra_producer":"Unexpected producer",
                  "wrong_clear":"Wrong reset clear fanin","lost_clear":"Scoped async clear exception missing",
                  "partial_mask":"Ignored decoder reset max", "partial_min":"Ignored decoder reset min",
                  "partial_clock":"Incomplete decoder reset max endpoint coverage",
                  "partial_disabled":"Incomplete decoder reset max endpoint coverage",
                  "relaxed_exception":"Nonordinary decoder reset","scope_collision":"No structural reset consumers",
                  "raw_bypass":"Raw reset bypass","raw_missing":"Raw reset bypass","wrong_domain":"Wrong-domain decoder reset",
                  "relaxed_max":"Wrong ordinary decoder reset max requirement","relaxed_min":"Wrong ordinary decoder reset min requirement",
                  "min_lost":"Incomplete decoder reset min endpoint coverage","all_unconstrained":"Missing worst decoder reset max",
                  "negative_slack":"negative decoder reset","broad_reset":"Ignored decoder reset","violated_skew":"Missing or violated routed bus-skew"}
    receipt={}
    for freq in ("166.667","200"):
        stage=out/("head-"+freq)
        subprocess.run(["python3",DUAL/"stage.py",frozen,stage,freq],check=True)
        for entry in (stage/"SHA256SUMS").read_text().splitlines():
            want,name=entry.split(maxsplit=1)
            if hashlib.sha256((stage/name).read_bytes()).hexdigest()!=want:raise ValueError(name)
        prefix=out/f"check-{freq}";prefix.mkdir()
        run(["tclsh",stage/"ports.tcl",newstub,stage/"board-ports.txt"],prefix/"ports.log")
        if "155 generated BD port declarations verified" not in (prefix/"ports.log").read_text():raise ValueError("Interface")
        lint(stage,newstub,prefix/"resident-lint.log",True)
        for mutation,msg in expected_bd.items():
            run(["tclsh",TB/"bd_fixture.tcl",stage,mutation],prefix/("bd-"+mutation+".log"),msg)
        for mutation,msg in expected_xdc.items():
            run(["tclsh",TB/"xdc_fixture.tcl",stage/"cdc_constraints.tcl",mutation],prefix/("xdc-"+mutation+".log"),msg)
        scale=[]
        for count in (4,4096):
            log=prefix/f"scale-{count}.log"
            run(["tclsh",TB/"xdc_fixture.tcl",stage/"cdc_constraints.tcl","valid",str(count)],log)
            line=next(x for x in log.read_text().splitlines() if x.startswith("FANOUT "))
            fields={k:int(v) for k,v in (item.split("=") for item in line.split()[1:])}
            if fields["scoped_worst_ignored_coverage_queries"]!=12:raise ValueError("Reset audit query count changed")
            scale.append(fields)
        receipt[freq]={"stage_manifest_sha256":hashlib.sha256((stage/"SHA256SUMS").read_bytes()).hexdigest(),
                       "bulk_reset_query_scaling":scale,"bd_fixture_cases":len(expected_bd),"mapped_design_fixture_cases":len(expected_xdc),"board_declarations":155}
    (out/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
    print(f"PASS scalar + 2 dual top elaborations, {sum(bool(msg) for msg in [*expected_xdc.values(),*expected_bd.values()])} negative graph/exception controls per candidate")

if __name__=="__main__":
    main()
