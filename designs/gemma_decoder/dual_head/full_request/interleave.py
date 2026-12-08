"""One synchronous N4 -> N4RMS insertion owned by the run03 controller."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from prepare import D, HERE, RUN, check, read, sha

ROOT=D.parent.parent
CONTROL=RUN/"n4-interleave"
N4=ROOT/"build/n4h1-full-request/build/r2"
RMS=ROOT/"build/n4rms-short2-prepared"


def record(path,value):
    # Expose only finished receipts. An existing receipt consumes the attempt.
    temp=path.with_name(path.name+f".{os.getpid()}.tmp")
    with temp.open("x") as f:
        f.write(json.dumps(value,indent=2,sort_keys=True)+"\n")
        f.flush()
        os.fsync(f.fileno())
    try:
        os.link(temp,path)
    finally:
        temp.unlink()


def grant():
    t,s=(RUN/(arm+"-short2/result.json") for arm in ("tier1","scalar"))
    m=RUN/"matched-short2.json"
    tinfo,sinfo,match=read(t),read(s),read(m)
    for entry in (tinfo,sinfo):
        check(entry["positions"]==7 and entry["output_ids"]==[9079,236761] and entry["retirements"]==3801
              and entry["hardware_feedback_edges"]==1 and entry["ffn_commands"]==126 and entry["process_rc"]==0,
              "whole short2 baseline incomplete")
    check(match["compared_descriptor_write_transcripts"]==3801 and
          sha(s.parent/"writes.bin")==sinfo["writes_sha256"]==tinfo["writes_sha256"]==match["write_transcript_sha256"],
          "unmatched whole short2 write receipt")
    return dict(schema="n4-short2-grant-v1",owner="ffn4_release_join",predecessor=RUN.name,
                nonce="r2-short2-interleave-01",tier1_sha256=sha(t),scalar_sha256=sha(s),matched_sha256=sha(m),
                heldout_sha256=sha(D/"holdout16-lines1-24-12-run/result.json"))


def idle():
    rows=subprocess.check_output(["ps","-axo","pid=,comm="],text=True).splitlines()
    return not any(Path(line.split(maxsplit=1)[1]).name=="Vobserved_decoder" for line in rows if line.strip())


def require_idle():
    # A lease is never revoked by elapsed time. If a launcher has lost its child,
    # keep waiting until that child actually retires before returning to run03.
    while not idle():time.sleep(15)


def child(config,arm,slot,tail=False):
    entry=config[arm]
    for rel,digest in entry["files"].items():
        check(sha(ROOT/rel)==digest,"successor source or scorer changed: "+rel)
    argv=[sys.executable,"-B",*entry["argv"]]
    if tail and arm=="n4":argv=argv+entry["tail_extra"]
    require_idle()
    with (slot/(arm+".log")).open("x") as log:
        p=subprocess.Popen(argv,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        record(slot/(arm+"-dispatch.json"),dict(launcher=p.pid,argv=argv))
        rc=p.wait()
    require_idle()
    check(rc==0,arm+" launcher exit "+str(rc))
    result=(N4 if arm=="n4" else RMS)/"full/result.json"
    r=read(result)
    check(r["complete"] and r["outputs"]==[9079,236761] and r["positions"]==7 and
          r["baseline_receipt_sha256"]==sha(RUN/"scalar-short2/result.json"),arm+" result/source incomplete")
    check((result.parent/"full.code").read_text().strip()=="0" and
          sha(result.parent/"writes.bin")==r["n4_writes_sha256"],arm+" process/write receipt")
    n4receipt=N4/"full/result.json"
    owner=read(N4.parent/"serial/status.json")
    check(owner["state"]=="complete" and owner["result_sha256"]==sha(n4receipt),"unverified standalone receipt")
    if arm=="n4rms":
        terminal=read(RMS/"status.json")
        check(terminal["state"]=="complete" and terminal["result_sha256"]==sha(result) and
              r["product"]=="N4RMS" and r["writes"]["commands"]==3801 and r["compared_full_n4_writes"] and
              r["standalone_n4_receipt"]==terminal["standalone_n4_receipt"]==sha(n4receipt),"unmatched N4RMS")
    return dict(result=str(result),sha256=sha(result),system_clock_cycles=r["system_clock_cycles"])


def execute(config,slot,runner,tail=False):
    receipts={}
    for arm,output in (("n4",N4),("n4rms",RMS)):
        try:
            receipts[arm]=runner(config,arm,slot,tail)
        except Exception as exc:
            require_idle()
            # A real failed output is retained and is never auto-replayed.
            claim=N4.parent/"serial/launch-claim.json" if arm=="n4" else RMS/"dispatch.lock"
            attempted=(output/"full").exists() or claim.exists()
            return dict(state="failed_after_launch" if attempted else "deferred_before_launch",arm=arm,
                        reason=repr(exc),receipts=receipts)
    return dict(state="complete",receipts=receipts)


def insert(status):
    CONTROL.mkdir()
    record(CONTROL/"grant.json",grant())
    status("n4_short2_interleave",grant_sha256=sha(CONTROL/"grant.json"))
    result=execute(read(HERE/"evidence/interleave-pins.json"),CONTROL,child)
    record(CONTROL/"outcome.json",result)
    status("n4_interleave_returned",outcome=result["state"],outcome_sha256=sha(CONTROL/"outcome.json"))
