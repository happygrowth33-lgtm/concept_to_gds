"""Collect the release reviewer's read-only mapped CDC audit after the Tier1 full job."""
import datetime
import json
from pathlib import Path
import subprocess as sp
import tarfile
import time

from controller import BOX,GUEST,P,PHYSICAL,REMOTE,RUN,command,guest_idle
from check_run import digest,need

TCL_SHA="34af2b7f68611c6191671ad5732c4a4a68ecf269ce493809455c900058b0e0dd"
TCL=PHYSICAL.parent/"tier1-200-release/experiments/kv260-full-runtime/resident4/release/tier1_topology.tcl"
OUT=RUN/"cdc-audit"
REPORTS=("topology.tsv","cdc-all.rpt","bus-skew.rpt","exceptions.rpt","clock-interaction.rpt","audit.log")


def status(label,detail):
    doc=dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),phase=label,detail=detail)
    tmp=RUN/"cdc-audit-status.new"
    tmp.write_text(json.dumps(doc)+"\n")
    tmp.replace(RUN/"cdc-audit-status.json")


def free():
    need(not (RUN/"HOLD").exists(),"owner HOLD on postroute audit")
    return guest_idle()


def main():
    (RUN/"cdc-audit-controller.lock").touch(exist_ok=False)
    need(digest(TCL)==TCL_SHA,"reviewer audit Tcl differs")
    original=RUN/"checkpoint-origin.json"
    status("WAIT_TIER1","full job and independent retained-checkpoint digest pending")
    while not original.is_file():time.sleep(60)
    identity=json.loads(original.read_bytes())
    if identity["terminal"]["phase"]!="ROUTED_PENDING_REVIEW":
        status("HELD","Tier1 full physical gate ended "+identity["terminal"]["phase"]);return
    need(digest(RUN/"source.tar")==P["stage_archive_sha"] and identity["stage_archive_sha256"]==P["stage_archive_sha"],
         "retained source selection differs")
    expected_dcp=identity["container_files_sha256"]["out/routed.dcp"]
    with tarfile.open(RUN/"source.tar") as tf:
        import hashlib
        checker=hashlib.sha256(tf.extractfile("cdc_constraints.tcl").read()).hexdigest()
    need(command(GUEST+["nerdctl","inspect","--format","{{.Image}}",P["container"]])==P["image"],"changed tool container")
    need(command(BOX+["sha256sum","/var/tmp/khh2-tini","/tools/Xilinx/Vivado/2022.2/bin/unwrapped/lnx64.o/vivado"]).splitlines()==
         [f"{P['tool_files'][p]}  {p}" for p in ("/var/tmp/khh2-tini","/tools/Xilinx/Vivado/2022.2/bin/unwrapped/lnx64.o/vivado")],
         "changed Vivado executable")
    count=0
    while count<3:
        count=count+1 if free() else 0
        status("WAIT_GUEST",f"{count}/3 idle samples")
        if count<3:time.sleep(60)
    OUT.mkdir()
    need(digest(TCL)==TCL_SHA,"changed reviewer script")
    with TCL.open("rb") as f:
        sp.run(BOX+["bash","-euc",'cd "$1"; set -C; cat > tier1_topology.tcl; sha256sum tier1_topology.tcl',
                    "stage",REMOTE],stdin=f,check=True)
    names=["out/routed.dcp","stage/cdc_constraints.tcl","tier1_topology.tcl"]
    expected=[expected_dcp,checker,TCL_SHA]
    def origin_rows(files):
        return command(BOX+["sh","-ec",'cd "$1"; shift; sha256sum "$@"',"origin",REMOTE,*files]).splitlines()
    need(origin_rows(names)==[f"{h}  {p}" for h,p in zip(expected,names)],"guest inputs differ before CDC audit")
    need(free(),"other physical job started before read-only audit")
    status("AUDITING","opening retained checkpoint in separate Vivado process")
    script='''set -euo pipefail
export LD_PRELOAD=/lib/x86_64-linux-gnu/libudev.so.1
export PATH=/tools/Xilinx/Vivado/2022.2/bin:$PATH
test ! -e cdc-audit
set -C
rc=0
vivado -mode batch -nojournal -nolog -source tier1_topology.tcl -tclargs out/routed.dcp stage/cdc_constraints.tcl cdc-audit > cdc-audit-stdout.log 2>&1 || rc=$?
if test -d cdc-audit; then mv cdc-audit-stdout.log cdc-audit/audit.log; fi
exit "$rc"
'''
    call=GUEST+["nerdctl","exec","-i","-w",REMOTE,P["container"],"/var/tmp/khh2-tini","-s","--","bash","-s"]
    rc=sp.run(call,input=script.encode()).returncode
    (RUN/"cdc-audit.rc").write_text(str(rc)+"\n")
    for name in REPORTS:
        src=REMOTE+"/cdc-audit/"+name
        if sp.run(BOX+["test","-s",src]).returncode==0:
            with (OUT/name).open("xb") as f:sp.run(BOX+["cat",src],stdout=f,check=True)
    need(rc==0,"Vivado checkpoint audit failed, rc="+str(rc))
    full_names=names+["cdc-audit/"+name for name in REPORTS]
    hashes=expected+[digest(OUT/name) for name in REPORTS]
    rows=origin_rows(full_names)
    need(len(rows)==9 and rows==[f"{sha}  {name}" for sha,name in zip(hashes,full_names)],"post-audit origin mismatch")
    (OUT/"audit-origin.sha256").write_text("\n".join(rows)+"\n")
    status("AWAITING_INDEPENDENT_REVIEW","nine original-container digests match; adjudicate native CDC rows")


if __name__=="__main__":
    try:main()
    except FileExistsError as exc:
        if exc.filename==str(RUN/"cdc-audit-controller.lock"):raise SystemExit("audit already claimed")
        status("HELD",repr(exc));raise
    except Exception as exc:
        status("HELD",repr(exc));raise
