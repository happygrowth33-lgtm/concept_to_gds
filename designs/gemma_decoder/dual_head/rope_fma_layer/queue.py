"""One authorized bounded PC32 simulation; wait for a quiet native-host window."""
import datetime
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from replay import sha,check,put

HERE=Path(__file__).resolve().parent


def state(folder,name,**fields):
    value=dict(state=name,controller_pid=os.getpid(),time=datetime.datetime.now(datetime.timezone.utc).isoformat(),**fields)
    temp=folder/"status.tmp"
    temp.write_text(json.dumps(value,indent=2,sort_keys=True)+"\n")
    temp.replace(folder/"status.json")


def memory():
    report=subprocess.check_output(["vm_stat"],text=True)
    def field(name):
        return int(re.search(r"^"+name+r":\s+(\d+)\.",report,re.M)[1])
    pagesize=int(re.search(r"page size of (\d+) bytes",report)[1])
    level=int(subprocess.check_output(["sysctl","-n","kern.memorystatus_vm_pressure_level"]))
    return time.monotonic(),(field("Swapins")+field("Swapouts"))*pagesize,level


def sample():
    t0,b0,level0=memory()
    time.sleep(2)
    t1,b1,level1=memory()
    rate=round((b1-b0)/(t1-t0))
    return dict(pressure_level=max(level0,level1),swap_bytes_per_second=rate)


def quiet(folder,force_full_tail=False):
    streak=0
    while streak<3:
        m=sample()
        tail=True
        if force_full_tail:
            campaign=folder.parent
            tail=all(json.loads((campaign/path/"status.json").read_text())["state"]=="complete"
                     for path in ("tier1-whole-request-run03","rmsnorm-perf-serial"))
        good=m["pressure_level"]<=2 and 0<=m["swap_bytes_per_second"]<=4*1024**2 and tail
        streak=streak+1 if good else 0
        state(folder,"awaiting_quiet_native_host",stable_samples=streak,requires_original_tail=force_full_tail,**m)
        if streak<3:
            time.sleep(8 if good else 25)


def build(folder,cmd,cwd,logname,monitor=True):
    with (folder/logname).open("xb") as log:
        proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,cwd=cwd,start_new_session=True)
        state(folder,"building_one_niced_candidate",child_pid=proc.pid)
        excessive=0
        while proc.poll() is None:
            if not monitor:
                time.sleep(3)
                continue
            m=sample()
            if proc.poll() is not None:
                break
            bad=m["pressure_level"]>2 or m["swap_bytes_per_second"]>64*1024**2
            excessive=excessive+1 if bad else 0
            if excessive>=3:
                os.killpg(proc.pid,signal.SIGTERM)
                proc.wait()
                state(folder,"compilation_deferred_to_normal_tail",**m)
                return False
        check(proc.returncode==0,"candidate compilation failed, see "+str(folder/logname))
    return True


def main(root,folder,vector):
    from replay import prepare
    folder.mkdir()
    put(folder/"controller.json",dict(pid=os.getpid(),source=sha(HERE/"replay.py"),controller=sha(Path(__file__)),
                                      pins=sha(HERE/"pins.json"),vector=sha(vector),priority=18))
    out=folder/"candidate"; cmd=prepare(root,out,vector)
    state(folder,"frozen_candidate_prepared")
    quiet(folder)
    if not build(folder,cmd,out/"stage/memory","build.log"):
        quiet(folder,force_full_tail=True)
        check(build(folder,cmd,out/"stage/memory","build-tail.log"),"candidate build again exceeded available memory; owner review required")
    put(out/"binary.json",dict(sha256=sha(out/"obj/Vobserved_decoder"),stage=sha(out/"stage.json")))
    quiet(folder)
    state(folder,"running_single_pc32_candidate")
    with (folder/"run.log").open("xb") as log:
        proc=subprocess.Popen([sys.executable,"-B",HERE/"replay.py","run",root,out],stdout=log,stderr=subprocess.STDOUT)
        state(folder,"running_single_pc32_candidate",child_pid=proc.pid)
        rc=proc.wait()
    check(rc==0,"candidate did not pass, see "+str(folder/"run.log"))
    result=out/"result.json"
    state(folder,"complete",result=str(result),result_sha256=sha(result))


if __name__=="__main__":
    root,folder,vector=[Path(s).resolve() for s in sys.argv[1:]]
    # An existing directory is a consumed claim, including after an unexpected exit.
    if folder.exists():
        raise SystemExit("one-shot folder exists")
    try:
        main(root,folder,vector)
    except FileExistsError:
        raise
    except Exception as exc:
        state(folder,"failed",reason=repr(exc))
        raise
