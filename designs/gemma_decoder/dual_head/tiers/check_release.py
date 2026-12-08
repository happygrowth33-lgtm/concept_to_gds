#!/usr/bin/env python3
"""Verify fresh physical stage manifests, actual hierarchy and ordered native scheduler witnesses."""
import argparse
import json
from pathlib import Path

from replay import clock_profile, digest
from stage_tier import HERE, R38, read_sums


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check(build, claude=None):
    release = HERE/"results"
    gold = json.loads((release/"qualification.json").read_text())
    inputs = json.loads((HERE/"inputs.json").read_text())
    for target, period, phase in (("166.667",6000,1177), ("200",5000,731)):
        original = build/("original-"+target)
        require(digest(original/"SHA256SUMS")==R38[target], "Wrong original clock-wrapper stage")
        original_sums = read_sums(original)
        for tier in ("original","tier1","tier2"):
            key = tier+"-"+target
            stage = build/key
            require(clock_profile(stage)==(period,phase), key+" clock mismatch")
            sums = read_sums(stage)
            require(set(sums)==set(original_sums),key+" file inventory")
            require(all(digest(stage/name)==sha for name,sha in sums.items()),key+" corrupt input")
            if tier!="original":
                require((stage/"SHA256SUMS").read_bytes()==(release/(key+".sha256")).read_bytes(),key+" stage manifest")
                changed = {name for name in sums if sums[name]!=original_sums[name]}
                require(changed=={"source-manifest.json"}|{"rtl/"+name for name,v in inputs.items() if tier in v["tiers"]},
                        key+" unexpected production differences")
                graph=json.loads((build/("hier-"+key)/"result.json").read_text())
                require(graph["stage_sha256"]==digest(stage/"SHA256SUMS"),key+" hierarchy stage mismatch")
                for field in ("active_fileset_rtl","ps_fixture_ports","checked_hierarchy","head_configuration","elaborated_head_and_system_clock_nets"):
                    require(graph[field]==gold["physical_top"][field],key+" hierarchy "+field)
            out=build/("replay-"+key)
            result=json.loads((out/"result.json").read_text())
            require(result==gold["scheduler"][key],key+" native replay")
            require(digest(out/"scheduled.bin")==gold["ordered_scheduler_witness_sha256"],key+" raw witness")
            if claude:
                campaign = claude/{"original":"orig","tier1":"tier1","tier2":"full"}[tier]
                independent = {name:sha for sha,name in (line.split(maxsplit=1) for line in (campaign/"TREE-SHA256").read_text().splitlines())}
                for name,v in inputs.items():
                    require(sums["rtl/"+name]==independent[v["bench_file"]],key+" independent source "+name)
                clock = "dual166" if period==6000 else "dual200"
                direct=json.loads((campaign/(clock+"-4096-12-matrix.json")).read_text())
                require(direct["witness_sha256"]==gold["independent_direct_witness_sha256"],key+" independent direct traffic")
    print("PASS four frozen physical manifests and elaborations, six native scheduler witnesses")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("--claude",type=Path,help="Optional independent D4e direct-campaign results directory")
    args=parser.parse_args()
    check(args.run.resolve(),args.claude)
