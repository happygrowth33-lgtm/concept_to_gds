"""Archive reviewed public summaries only; private model data and raw tensors stay local."""
import argparse
import datetime
from pathlib import Path
import subprocess
import time

from audit_writes import audit
from prepare import HERE, RUN, check, read, sha
from queue import ORDER, put

PUBLIC=HERE/"evidence"
SOURCE="0f145ed6fbfe575f3dd794a4b49aa3e7705cddbd"


def archive(label,value,push=False):
    dest=PUBLIC/(label+".json")
    check(not dest.exists(),"existing immutable archive "+label)
    put(dest,value)
    args=["git","-C",str(HERE)]
    subprocess.run(args+["add","--",str(dest)],check=True)
    subprocess.run(args+["-c","user.name=Codex","-c","user.email=codex@users.noreply.github.com","commit","--only","-m","Archive full-request RTL "+label,"--",str(dest)],check=True)
    if push:subprocess.run(args+["push","origin","HEAD:refs/heads/experiment/r2-tier1-whole-request"],check=True)


def main(push):
    for shape,n,arm in ORDER:
        case=f"{arm}-{shape}{n}"
        out=RUN/case
        while not (out/"result.json").is_file():
            state=read(RUN/"status.json")
            if state["state"]=="failed":
                archive(("failed-"+case if (out/"launch.json").exists() else "blocked-before-"+case)+"-"+RUN.name,dict(case=case,state=state,scope="unqualified RTL simulation",
                     stdout_last=(out/"full.csv").read_bytes()[-450:].decode(errors="replace") if (out/"full.csv").is_file() else None,
                     stderr=(out/"full.err").read_text()[-800:] if (out/"full.err").is_file() else None),push)
                return
            time.sleep(30)
        r=read(out/"result.json")
        a=audit(out)
        check(a["sha256"]==r["writes_sha256"] and a["commands"]==r["retirements"],"independent write audit failed")
        archive(case,dict(simulator_source=SOURCE,receipt_sha256=sha(out/"result.json"),**r,observer_write_audit=a),push)
        if arm=="scalar":
            match=RUN/f"matched-{shape}{n}.json"
            while not match.exists():
                check(read(RUN/"status.json")["state"]!="failed","comparison failed before matched receipt")
                time.sleep(2)
            archive(f"matched-{shape}{n}",dict(**read(match),scope="simulated MMIO intervals",receipt_sha256=sha(match)),push)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--push",action="store_true")
    main(ap.parse_args().push)
