"""Reserve the first idle full-decoder lane after the existing heldout model."""
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from replay import check,prepare,put,sha
from queue import memory,sample,state

HERE=Path(__file__).resolve().parent
RUN_PID=65364
RUN_START="Tue Dec  8 15:24:59 2026"
PRIOR_PID=87135


def ps(pid,fields):
    return subprocess.run(["ps","-p",str(pid),"-o",fields],capture_output=True,text=True).stdout.strip()


def owned(d):
    cmd=d/"tier1-whole-request/designs/gemma_decoder/dual_head/full_request/queue.py"
    ident=ps(RUN_PID,"lstart=,command=")
    check(ident.startswith(RUN_START) and ident.endswith(str(cmd)+" --resume-idle"),"run03 owner changed")
    return ident


def tasknames():
    lines=subprocess.check_output(["ps","-axo","comm="],text=True).splitlines()
    return [Path(x.strip()).name for x in lines]


def resume(d):
    owned(d)
    os.kill(RUN_PID,signal.SIGCONT)


def guard(folder):
    # Independent liveness release if the boundary owner disappears unexpectedly.
    data=json.loads((folder/"controller.json").read_bytes())
    owner=data["pid"]
    while True:
        if (folder/"released.json").exists():
            return
        if not ps(owner,"comm="):
            while "r2_fma_pc32_only" in tasknames():
                time.sleep(2)
            resume(folder.parent)
            put(folder/"recovered-owner-release.json",dict(owner=owner,resumed=RUN_PID))
            return
        time.sleep(5)


def run_limited(cmd,cwd,log,max_s,folder):
    with log.open("xb") as output:
        child=subprocess.Popen(cmd,stdout=output,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,
                               cwd=cwd,start_new_session=True)
        state(folder,"running_"+log.stem,child_pid=child.pid,maximum_wall_seconds=max_s)
        start=time.monotonic()
        critical=0
        while child.poll() is None:
            time.sleep(2)
            if child.poll() is not None:
                break
            level=memory()[2]
            critical=critical+1 if level>2 else 0
            if critical>=2 or time.monotonic()-start>max_s:
                os.killpg(child.pid,signal.SIGTERM)
                child.wait()
                raise ValueError("critical host pressure or wall budget expired in "+log.stem)
        check(child.returncode==0,log.stem+" failed rc="+str(child.returncode))


def main(root,folder,vector):
    d=folder.parent
    order=d/"tier1-whole-request-run03"
    folder.mkdir()
    old=d/"rope-fma-layer-run01"
    check(not ps(PRIOR_PID,"comm=") and not (old/"candidate/obj").exists() and not (old/"candidate/run").exists(),
          "old pressure waiter still active or already launched")
    queue_dir=d/"tier1-whole-request/designs/gemma_decoder/dual_head/full_request"
    sys.path.insert(0,str(queue_dir))
    spec=importlib.util.spec_from_file_location("run03_original",queue_dir/"queue.py")
    original=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    ident=owned(d)
    current=json.loads((order/"status.json").read_bytes())
    check(current["controller_pid"]==RUN_PID and current["state"]=="waiting_for_scalar_heldout" and
          original.active()==[29361] and not original.ready(),"run03 not at pending heldout boundary")
    cmd=prepare(root,folder/"candidate",vector)
    put(folder/"controller.json",dict(pid=os.getpid(),unmodified_run03_pid=RUN_PID,run03_identity=ident,
                                     source=sha(Path(__file__)),pins=sha(HERE/"pins.json"),earlier=PRIOR_PID))
    with (folder/"guard.log").open("xb") as log:
        watchdog=subprocess.Popen([sys.executable,"-B",__file__,"guard",folder],stdout=log,stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL,start_new_session=True)
    put(folder/"guard.json",dict(pid=watchdog.pid,owner=os.getpid()))
    stopped=False
    try:
        os.kill(RUN_PID,signal.SIGSTOP);stopped=True
        check("T" in ps(RUN_PID,"stat=") and not subprocess.run(["pgrep","-P",str(RUN_PID)],capture_output=True).stdout.strip(),
              "run03 was not an idle unlaunched waiter")
        check(json.loads((order/"status.json").read_bytes())==current and not (order/"tier1-illegal").exists(),
              "an original arm was already launched")
        state(folder,"reserved_after_live_heldout",original_waiter_pid=RUN_PID,heldout_model_pid=29361,
              recovery_guard_pid=watchdog.pid)
        while not original.ready():
            time.sleep(10)
        # Completion, exact receipt/identity, original owner exit, no full model:
        # ready() is the actual unchanged mandatory run03 predecessor verifier.
        put(folder/"natural-boundary.json",dict(heldout=sha(d/"holdout16-lines1-24-12-run/result.json"),
                                               predecessor_status=sha(d/"holdout16-lines1-24-12-run/queue-status.json")))
        m=sample()
        state(folder,"exclusive_native_boundary",**m)
        check(m["pressure_level"]<=2,"host reports critical pressure after heldout release")
        out=folder/"candidate"
        run_limited(cmd,out/"stage/memory",folder/"build.log",120,folder)
        put(out/"binary.json",dict(sha256=sha(out/"obj/Vobserved_decoder"),stage=sha(out/"stage.json")))
        check(not original.active() and "r2_fma_pc32_only" not in tasknames(),"concurrent model")
        # replay.py itself bounds and reaps the inner simulation process group.
        with (folder/"run.log").open("xb") as log:
            child=subprocess.Popen([sys.executable,"-B",HERE/"replay.py","run",root,out],stdout=log,stderr=subprocess.STDOUT)
            state(folder,"running_single_pc32_candidate",child_pid=child.pid)
            check(child.wait()==0,"candidate failed or exceeded its 32s wall budget")
        target=out/"result.json"
        state(folder,"complete",result=str(target),result_sha256=sha(target))
    except BaseException as exc:
        state(folder,"stopped",reason=repr(exc))
        raise
    finally:
        if stopped:
            resume(d)
        put(folder/"released.json",dict(run03_pid=RUN_PID,resumed=stopped))


if __name__=="__main__":
    if sys.argv[1]=="guard":
        guard(Path(sys.argv[2]))
    else:
        main(*(Path(v).resolve() for v in sys.argv[1:]))
