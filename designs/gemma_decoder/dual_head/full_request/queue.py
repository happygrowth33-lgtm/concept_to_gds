"""Run one complete RTL model at a time after the assigned scalar heldout slot."""
import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import time

from prepare import D, HERE, PINS, RUN, check, read, sha
from score import inputs, score
import interleave

def predecessor():
    plan=read(HERE/"evidence/predecessor-recovery.json")
    return D/plan["directory"],plan

ORDER=[(shape,n,arm) for shape,n in (("short",2),("short",16),("storage",16)) for arm in ("tier1","scalar")]


def put(path,value):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(value,indent=2,sort_keys=True)+"\n")
    temp.replace(path)


def state(label,**fields):
    value=dict(state=label,updated=datetime.datetime.now(datetime.timezone.utc).isoformat(),controller_pid=os.getpid(),**fields)
    put(RUN/"status.json",value)
    with (RUN/"events.jsonl").open("a") as log:log.write(json.dumps(value)+"\n")


def active():
    text=sp.check_output(["ps","-axo","pid=,comm="],text=True)
    return [int(line.split()[0]) for line in text.splitlines() if line.strip() and Path(line.split(maxsplit=1)[1]).name=="Vobserved_decoder"]


def ready():
    heldout,plan=predecessor()
    check(sha(heldout/"queue-plan.json")==plan["plan_sha256"],"heldout recovery plan drift")
    s=read(heldout/plan["status_file"])
    check(s["controller_pid"]==plan["pid"] and s["controller_identity"]==plan["identity"],"heldout identity changed")
    check(s["state"] not in ("failed","blocked_joined_error"),"predecessor requires owner disposition: "+s["state"])
    if s["state"]!="complete":return False
    f=heldout/"result.json"
    check(s["result_sha256"]==sha(f),"heldout receipt digest")
    r=read(f)
    check(r["complete"] and r["sim_return"]=="0" and r["input_positions"]==34 and r["feedback_edges"]==15
          and r["retirements"]==18477 and len(r["ddr_ids"])==16 and r["ddr_ids"]==r["mmio_ids"],"incomplete heldout")
    ps=sp.run(["ps","-p",str(plan["pid"]),"-o","lstart=,comm="],capture_output=True,text=True)
    check(ps.returncode in (0,1),"heldout PID unobservable")
    return (not ps.stdout.strip().startswith(plan["identity"].split("     /")[0])) and not active()


def check_binary(arm):
    b=RUN/arm
    check(sha(b/"binary.json")==sha(HERE/"evidence"/(arm+"-binary.json")),"precompiled receipt drift")
    m=read(b/"binary.json")
    check(sha(b/"source.tar")==PINS[arm]==m["archive_sha256"] and sha(b/"obj/Vobserved_decoder")==m["binary_sha256"]
          and sha(b/"obj/Vobserved_decoder__ALL.a")==m["archive_model_sha256"],"binary selection differs")
    for f,key in (("ffn_system.cpp","harness_sha256"),("axi_memory.hpp","memory_model_sha256"),("observed_decoder.sv","observed_top_sha256")):
        check(sha(HERE/f)==sha(b/f)==m[key],"changed harness "+f)
    stage=b/"stage"
    check(sha(stage/"SHA256SUMS")==m["manifest_sha256"],"changed stage manifest")
    for entry in (stage/"SHA256SUMS").read_text().splitlines():
        h,f=entry.split()
        check(sha(stage/f)==h,"simulated source changed: "+f)


def prepare_inputs():
    for arm in ("tier1","scalar"):check_binary(arm)
    for shape in ("short","storage"):inputs(shape)
    target=RUN/"short2-fixture"
    original=D/"full16-run/fixture"
    target.mkdir()
    for src in original.iterdir():
        if src.name!="request.tsv":(target/src.name).symlink_to(src.resolve())
    lines=(original/"request.tsv").read_text().splitlines()
    (target/"request.tsv").write_text(lines[0]+"\n"+" ".join(lines[1].split()[:2])+"\n"+lines[2]+"\n")
    bad=RUN/"illegal-fixture"
    bad.mkdir()
    for src in target.iterdir():
        if src.name!="request.tsv":(bad/src.name).symlink_to(src.resolve())
    lines=(target/"request.tsv").read_text().splitlines()
    lines[0]=" ".join(["262144",*lines[0].split()[1:]])
    (bad/"request.tsv").write_text("\n".join(lines)+"\n")


def simulate(arm,fixture,out,limit):
    check(not active(),"another whole-decoder simulator is using the slot")
    check_binary(arm)
    out.mkdir()
    binary=RUN/arm/"obj/Vobserved_decoder"
    args=[str(binary),str(fixture),"normal",str(limit),"striped",str(out),"192","96"]
    cwd=RUN/arm/"stage/memory"
    with (out/"full.csv").open("x") as log,(out/"full.err").open("x") as err:
        proc=sp.Popen(["nice","-n","15",*args],cwd=cwd,stdout=log,stderr=err)
        put(out/"launch.json",dict(pid=proc.pid,argv=args,cwd=str(cwd),binary_sha256=sha(binary)))
        state("running",case=out.name,pid=proc.pid,output=str(out))
        rc=proc.wait()
    (out/"full.code").write_text(str(rc)+"\n")
    return rc


def compare(shape,count):
    reports=[read(RUN/f"{arm}-{shape}{count}/result.json") for arm in ("tier1","scalar")]
    t,s=reports
    for k in ("writes_sha256","output_ids","delivered_hex","positions","retirements","watched_results","ffn_commands","hardware_feedback_edges"):
        check(t[k]==s[k],"matched-arm disagreement: "+k)
    check(t["raw_sha256"]["ffn-in.bin"]==s["raw_sha256"]["ffn-in.bin"] and
          t["raw_sha256"]["ffn-out.bin"]==s["raw_sha256"]["ffn-out.bin"],"FFN bytes differ")
    fields=("prompt_to_first_ns","post_first_to_final_ns","prompt_to_final_ns")
    out=dict(prompt=shape,outputs=count,compared_descriptor_write_transcripts=t["retirements"],
             write_transcript_sha256=t["writes_sha256"],timing={k:dict(tier1=t[k],scalar=s[k],speedup=s[k]/t[k]) for k in fields})
    put(RUN/f"matched-{shape}{count}.json",out)


def verify_idle_boundary():
    # The original waiter is retired by the owner while the heldout model still
    # owns the host; it has no candidate children, launches, or completed work.
    previous=read(RUN/"status.json")
    events=[json.loads(row) for row in (RUN/"events.jsonl").read_text().splitlines()]
    check(len(events)==1 and previous==events[0] and previous["controller_pid"]==30253 and
          previous["state"]=="waiting_for_scalar_heldout","old waiter no longer at safe boundary")
    for shape,count,arm in ORDER:check(not (RUN/f"{arm}-{shape}{count}").exists(),"an old arm was already started")
    for arm in ("tier1","scalar"):
        check(not (RUN/(arm+"-illegal")).exists(),"illegal control already started")
        check_binary(arm)
    for shape in ("short","storage"):inputs(shape)
    original=D/"full16-run/fixture"
    lines=(original/"request.tsv").read_text().splitlines()
    lines[1]=" ".join(lines[1].split()[:2])
    for name in ("short2-fixture","illegal-fixture"):
        if name=="illegal-fixture":lines[0]=" ".join(["262144",*lines[0].split()[1:]])
        for f in original.iterdir():
            stored=RUN/name/f.name
            if f.name=="request.tsv":check(stored.read_text()=="\n".join(lines)+"\n","changed shortened request")
            else:check(stored.resolve()==f.resolve(),"changed linked fixture member")
    return previous


def adopt_idle_waiter():
    check(not sp.run(["ps","-p","30253","-o","comm="],capture_output=True).stdout.strip(),"old waiter still alive")
    interleave.record(RUN/"retired-waiter.json",verify_idle_boundary())


def main():
    resume=sys.argv[1:]==["--resume-idle"]
    check(resume or len(sys.argv)==1,"unknown queue mode")
    lock=RUN/("interleave-controller.lock" if resume else "controller.lock")
    try:lock.touch(exist_ok=False)
    except FileExistsError:raise SystemExit("existing one-shot controller")
    if resume:adopt_idle_waiter()
    else:prepare_inputs()
    heldout,plan=predecessor()
    if not resume:put(RUN/"order.json",dict(order=ORDER,heldout=str(heldout),scope="whole decoder RTL simulation"))
    interleave.record(RUN/"interleave-order.json",dict(controller_pid=os.getpid(),initial_waiter=30253,
                      pinned_launchers=sha(HERE/"evidence/interleave-pins.json"),
                      sequence=["heldout","tier1-short2","scalar-short2","n4-short2","n4rms-short2",
                                "tier1-short16","scalar-short16","tier1-storage16","scalar-storage16","dense-rms"]))
    state("waiting_for_scalar_heldout",predecessor=str(heldout/plan["status_file"]),active_full_sim=active())
    while not ready():time.sleep(30)
    for arm in ("tier1","scalar"):
        bad=RUN/(arm+"-illegal")
        check(simulate(arm,RUN/"illegal-fixture",bad,8192)==2,"illegal token incorrectly accepted")
        check((bad/"full.err").read_text().startswith("Unexpected terminal MMIO status 38 cycle=")
              and (bad/"full.csv").read_text().splitlines()[-1:] == ["submit,0,262144,0"],"wrong illegal token fault")
    for shape,count,arm in ORDER:
        _,fixture,_=inputs(shape)
        if count==2:fixture=RUN/"short2-fixture"
        out=RUN/f"{arm}-{shape}{count}"
        check(simulate(arm,fixture,out,500000000)==0,"simulation failed; inspect "+str(out))
        result=score(arm,shape,count,out)
        put(out/"result.json",result)
        if arm=="scalar":compare(shape,count)
        state("case_verified",case=out.name,result_sha256=sha(out/"result.json"))
        if (shape,count,arm)==("short",2,"scalar"):interleave.insert(state)
    state("complete",comparisons=[str(RUN/f"matched-{s}{n}.json") for s,n in (("short",2),("short",16),("storage",16))])


if __name__=="__main__":
    try:main()
    except FileExistsError as e:
        if e.filename==str(RUN/"controller.lock"):sys.exit("existing one-shot controller")
        state("failed",reason=repr(e));raise
    except Exception as e:
        state("failed",reason=repr(e));raise
