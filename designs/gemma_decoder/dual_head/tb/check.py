#!/usr/bin/env python3
"""Replay nine endpoint clock/phase combinations and compare the scalar witness."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

TB=Path(__file__).resolve().parent
PROFILES={"single":[(8000,0)],"dual":[(5000,731),(5000,0),(5000,1),(5000,2499),(6000,1177),(6000,0),(6000,1),(6000,2999)]}
ORACLE="2eb4a90782f39e63483f1fd8eb52481179c58c9d23253f5faa5f927a8ec7a902"
def digest(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("build",type=Path);ap.add_argument("arena",type=Path);ap.add_argument("fixtures",type=Path)
    a=ap.parse_args()
    build,arena,fixtures=map(Path.resolve,(a.build,a.arena,a.fixtures))
    build.mkdir()
    files=["cases.tsv","op16-blk.0.attn_q.weight/act.bin","op16-blk.0.attn_q.weight/gate.bin","L10-decode-0/act.bin","L10-decode-0/down.bin"]
    receipt={"arena_sha256":digest(arena),"fixtures_sha256":{k:digest(fixtures/k) for k in files},"profiles":[]}
    expected=json.loads((TB/"fixture-sha256.json").read_text())
    if (receipt["arena_sha256"],receipt["fixtures_sha256"])!=(expected["arena_sha256"],expected["fixtures_sha256"]):
        raise ValueError("Native test inputs differ from frozen receipt")
    for mode,profiles in PROFILES.items():
        out=build/mode
        subprocess.run(["bash",TB/"build.sh",out,mode],check=True)
        for period,phase in profiles:
            stem=f"{period}-{phase}"
            witness=out/("witness-"+stem+".bin")
            log=out/("test-"+stem+".log")
            with log.open("w") as f:
                subprocess.run([out/"obj/Vhead_cut_test",arena,fixtures,str(period),str(phase),witness],cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True)
            sha=digest(witness)
            if sha!=ORACLE or log.read_text().splitlines()[-1]!="PASS":raise ValueError(stem)
            receipt["profiles"].append({"mode":mode,"head_period_ps":period,"phase_ps":phase,"witness_sha256":sha})
    (build/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
    print("PASS",len(receipt["profiles"]),"profiles",ORACLE)

if __name__=="__main__":
    main()
