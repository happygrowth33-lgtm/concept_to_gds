#!/usr/bin/env python3
"""Recompute each archived verdict offline and check the Git ancestry."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

p = argparse.ArgumentParser()
p.add_argument("archive", type=Path)
args = p.parse_args()
here = Path(__file__).resolve().parent
repo = here.parents[2]
contract = json.loads((args.archive/"campaign.json").read_text())
champion = contract["genesis"]
report = json.loads((args.archive/"report.json").read_text())
promotions = 0
genome = "systems/ssd_npu/gemma_evolution/genome.json"
def git(*argv):
    return subprocess.check_output(["git","-C",str(repo),*argv], text=True).strip()
for source in ["client.patch", "board.py", "evaluate.py", "spec.md", "binary-manifest.json", "holdout.json",
               "../gemma_board/client.cpp", "../gemma_board/contract.json", "../gemma_board/prompts.json",
               "../gemma_board/evidence/ollama.json"]:
    path = (here/source).resolve().relative_to(repo)
    if git("hash-object", str(path)) != git("rev-parse", champion+":"+str(path)):
        raise ValueError(f"working copy differs from frozen Genesis input {path}")
for n in range(1, report["attempted"]+1):
    directory = args.archive/"generations"/f"g{n:03d}"
    result = json.loads((directory/"result.json").read_text())
    live = directory/result["evaluator_evidence"]
    if result["parent"] != champion or git("rev-parse",result["candidate"]+"^") != champion:
        raise ValueError(f"generation {n}: wrong git ancestry")
    if git("diff","--name-only",champion,result["candidate"]) != genome:
        raise ValueError(f"generation {n}: candidate changes frozen inputs")
    for ref, config in [(champion,"parent"),(result["candidate"],"candidate")]:
        if json.loads(git("show",ref+":"+genome)) != json.loads((directory/f"{config}.json").read_text()):
            raise ValueError(f"generation {n}: genome mismatch")
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp)
        shutil.copyfile(live/"board.json",out/"board.json")
        subprocess.run([sys.executable, str(here/"evaluate.py"), "--campaign",str(args.archive),
                        "--generation",str(n),"--parent-config",str(directory/"parent.json"),
                        "--candidate-config",str(directory/"candidate.json"),"--out",str(out)], check=True)
        replay = json.loads((out/"verdict.json").read_text())
        if replay != json.loads((live/"verdict.json").read_text()) or replay["promote"] != result["promote"]:
            raise ValueError(f"generation {n}: verdict mismatch")
    if result["promote"]:
        champion = result["candidate"]
        promotions += 1
    if champion != result["champion"]:
        raise ValueError(f"generation {n}: unexpected champion")
if champion != report["champion"] or promotions != report["promoted"]:
    raise ValueError("invalid final campaign report")
print(f"Verified {report['attempted']} board trials, {promotions} promotions, champion {champion}")
