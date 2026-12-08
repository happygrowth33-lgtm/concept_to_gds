"""Release dense RMS only after all four long cases and run03 owner exit."""
from pathlib import Path
import subprocess
import time

from prepare import D,HERE,RUN,check,read,sha
from interleave import CONTROL,child,idle,record,require_idle


def main():
    (RUN/"interleave-tail.lock").touch(exist_ok=False)
    target=D/"rmsnorm-perf-serial"
    plan=read(RUN/"interleave-order.json");pid=plan["controller_pid"]
    while True:
        s=read(RUN/"status.json")
        check(s["state"]!="failed","run03 failure; no dense RMS release")
        if s["state"]=="complete" and s["controller_pid"]==pid:
            observed=subprocess.run(["ps","-p",str(pid),"-o","comm="],capture_output=True,text=True)
            if observed.returncode==1 and not observed.stdout.strip() and idle():break
        time.sleep(30)
    for shape,n in (("short",2),("short",16),("storage",16)):
        match=read(RUN/f"matched-{shape}{n}.json")
        for arm in ("tier1","scalar"):
            case=read(RUN/f"{arm}-{shape}{n}/result.json")
            check(case["outputs"]==n and case["process_rc"]==0 and
                  case["writes_sha256"]==match["write_transcript_sha256"],"missing successful matched pair")
    record(target/"owner-release.json",dict(owner="ffn4_release_join",predecessor=RUN.name,released=True))
    previous=read(CONTROL/"outcome.json")
    if previous["state"]!="deferred_before_launch":return
    while True:
        dense=read(target/"status.json")
        check(dense["state"] not in ("failed","stopped","error"),"dense RMS tail did not succeed")
        if dense["state"]=="complete" and idle():
            path=D/"rmsnorm-perf-prefix01/run/result.json"
            check(Path(dense["receipt"])==path,"unexpected dense result path")
            result=read(path)
            check(result["retirements"]==27 and result["rms_commands"]==7 and
                  result["control_trace_sha256"]=="f81a043915ea7710825f0713e4d53942e5ef1e9e78c12d20080a7148d877040e",
                  "unverified dense RMS receipt")
            break
        time.sleep(30)
    tail=CONTROL/"original-order-fallback"
    tail.mkdir()
    config=read(HERE/"evidence/interleave-pins.json")
    result=dict(previous["receipts"])
    for arm in ("n4","n4rms"):
        if arm in result:continue
        try:result[arm]=child(config,arm,tail,tail=True)
        except Exception as exc:
            require_idle()
            record(tail/"outcome.json",dict(state="stopped",reason=repr(exc),receipts=result))
            return
    record(tail/"outcome.json",dict(state="complete",receipts=result))


if __name__=="__main__":main()
