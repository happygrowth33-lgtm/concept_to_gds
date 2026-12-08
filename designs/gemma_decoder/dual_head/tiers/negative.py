#!/usr/bin/env python3
"""Exercise wrong scalar, tier, patch, physical file, and disconnected hierarchy controls."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from hierarchy import head_instances
from replay import clock_profile
from stage_tier import HERE


def rejects(label, cmd, reason):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if not result.returncode or reason not in result.stderr:
        raise ValueError(f"{label}: expected {reason}, got {result.stderr[-500:]}")
    print(f"PASS rejected {label}")


def check(scalar, good, vvp, build):
    os.setpriority(os.PRIO_PROCESS, 0, 20)
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        p = Path(tmp)
        dual = p/"designs/gemma_decoder/dual_head"
        shutil.copytree(HERE.parent, dual)
        shutil.copytree(HERE.parents[1]/"rtl", dual.parent/"rtl")
        gen = dual/"tiers/stage_tier.py"
        target = p/"output"
        cmd = [sys.executable, gen, scalar, target, "200", "tier1"]
        rejects("wrong scalar stage", [*cmd[:2], good, *cmd[3:]], "Wrong scalar img03 manifest")
        rejects("unrecognized tier", [*cmd[:-1], "tier0"], "invalid choice")
        patch = dual/"tiers/pfl_fused_input_fast_r.v.patch"
        old = patch.read_bytes()
        patch.write_bytes(old + b"\n")
        rejects("changed replacement", cmd, "SHA-256 mismatch")
        patch.unlink()
        rejects("missing replacement", cmd, "No such file")
        patch.write_bytes(old)
        inputs = dual/"tiers/inputs.json"
        altered = json.loads(inputs.read_text())
        altered["049_gemma_q8_exact.sv"]["tiers"].append("tier1")
        inputs.write_text(json.dumps(altered))
        rejects("tier1 mis-selects q8_p2", cmd, "SHA-256 mismatch")
        if target.exists():
            raise ValueError("Rejected stage was published")
        altered_stage = p/"tampered"
        shutil.copytree(good, altered_stage)
        rtl = altered_stage/"rtl/049_gemma_q8_exact.sv"
        rtl.write_text(rtl.read_text()+"\n")
        rejects("changed selected physical RTL",
                [sys.executable, HERE/"hierarchy.py", altered_stage, p/"badlint"], "ValueError: rtl/049_gemma_q8_exact.sv")
        # Keep the actual linked design and relabel one reachable dot. An unrelated copy of the
        # original module name still exists in the three other lanes.
        meta = altered_stage/"source-manifest.json"
        original = json.loads(meta.read_text())
        for field, value, reason in (("head_target_mhz",250,"Unsupported stage clock"),
                                     ("system_target_mhz",200,"Unsupported stage clock"),
                                     ("head_target_mhz",166.667,"Clock source disagrees")):
            meta.write_text(json.dumps({**original,field:value}))
            try:
                clock_profile(altered_stage)
            except ValueError as e:
                if reason not in str(e):
                    raise
            else:
                raise ValueError(f"Incorrect {field}={value} accepted")
            print(f"PASS rejected {field}={value} with 200 MHz source")
        compiled = p/"wrong.vvp"
        source = vvp.read_bytes()
        anchor = b'.scope module, "dot" "gemma_q8_exact"'
        if source.count(anchor) != 4:
            raise ValueError("Missing source fixture instances")
        compiled.write_bytes(source.replace(anchor,b'.scope module, "unused" "gemma_q8_exact"', 1))
        try:
            head_instances(compiled)
        except ValueError as e:
            if ".lane.dot" not in str(e):
                raise
        else:
            raise ValueError("Disconnected head dot accepted")
        print("PASS rejected absent reachable dot")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("scalar","good","vvp","build"):
        p.add_argument(name,type=Path)
    args=p.parse_args()
    check(*(v.resolve() for v in vars(args).values()))
