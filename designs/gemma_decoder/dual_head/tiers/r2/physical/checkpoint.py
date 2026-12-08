"""Capture retained checkpoint identity from the original Tier1 container after terminal collection."""
import datetime
import json
from pathlib import Path
import subprocess
import time

from controller import BOX, GUEST, P, REMOTE, RUN, command
from check_run import digest,need


def main():
    dest=RUN/"checkpoint-origin.json"
    with (RUN/"checkpoint-observer.lock").open("x") as f:
        f.write(datetime.datetime.now(datetime.timezone.utc).isoformat()+"\n")
    while True:
        state=json.loads((RUN/"status.json").read_bytes())
        if state["phase"] in ("HOLD","ROUTED_PENDING_REVIEW"):break
        time.sleep(60)
    events=[json.loads(l) for l in (RUN/"events.jsonl").read_text().splitlines()]
    record={"job":P["job"],"terminal":state,"scope":"retained original-container checkpoint identity"}
    if any(e["phase"]=="LAUNCH" for e in events):
        need(command(GUEST+["nerdctl","inspect","--format","{{.Image}}",P["container"]])==P["image"],"tool container drift")
        args=['bash','-eu','-c',
              'cd "$1"; test "$(sha256sum source.tar | cut -d" " -f1)" = "$2"; '
              'test "$(sha256sum stage/SHA256SUMS | cut -d" " -f1)" = "$3"; '
              'for f in out/routed.dcp out/generated_wrapper.v out/vivado.log; do if test -s "$f"; then sha256sum "$f"; fi; done',
              'origin',REMOTE,P["stage_archive_sha"],P["stage_manifest_sha"]]
        retained={name:sha for sha,name in (r.split() for r in command(BOX+args).splitlines())}
        for name in ("out/generated_wrapper.v","out/vivado.log"):
            if name in retained and (RUN/name).exists():need(digest(RUN/name)==retained[name],"wrong retained "+name)
        if state["phase"]=="ROUTED_PENDING_REVIEW":need("out/routed.dcp" in retained,"retained routed DCP is absent")
        record["guest_directory"]=REMOTE
        record["stage_archive_sha256"]=P["stage_archive_sha"]
        record["container_files_sha256"]=retained
    else:
        record["checkpoint_observation"]="full job never launched"
    record["utc"]=datetime.datetime.now(datetime.timezone.utc).isoformat()
    with dest.open("x") as f:json.dump(record,f,indent=2,sort_keys=True);f.write("\n")


if __name__=="__main__":main()
