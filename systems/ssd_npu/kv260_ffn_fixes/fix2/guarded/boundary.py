"""Run the frozen independent over-offer bench with outputs confined to this revision."""
import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
DEFAULT=HERE.parents[1]/"integration"

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--integration",type=Path,default=DEFAULT)
    args=parser.parse_args()
    borrowed=args.integration.resolve()
    sys.path.insert(0,str(borrowed))
    import check_boundary as verifier
    prefix,commands,beats,expected=verifier.fixtures()
    out=HERE/"verify"
    out.mkdir(exist_ok=True)
    # Compare calls use HERE for both source aliases and sink directories.
    # Keep all outputs under this candidate and old candidate inputs read-only.
    for label,rtl in (("rev1",HERE.parent/"rtl"),("rev2",HERE/"rtl")):
        sub=out/label
        sub.mkdir(exist_ok=True)
        if not (sub/"rtl").exists(): (sub/"rtl").symlink_to(rtl,target_is_directory=True)
        verifier.HERE=out
        root=out/"runs"
        # The imported checker requests a new output directory for every run.
        # Move previous runs to a sibling when replayed to preserve them.
        if (root/f"boundary-{label}").exists():
            old=root/f"boundary-{label}"
            i=1
            while old.with_name(old.name+f".{i}").exists():i+=1
            old.rename(old.with_name(old.name+f".{i}"))
        verifier.compare(label,prefix,commands,beats,expected)
        item=json.loads((root/f"boundary-{label}/result.json").read_text())
        assert len(item["cases"])==4
        for case in item["cases"]:
            if label=="rev1":
                assert case["status"]=="command_boundary_failure" and case["accepted_total"]==130 and case["expected_total"]==129
            else:
                assert case["status"]=="pass" and case["row_results"]==len(expected) and case["exact_beats"]==beats
if __name__=="__main__":
    main()
