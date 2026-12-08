#!/usr/bin/env python3
"""Build a complete D4e Vivado input directory from exact frozen img03 inputs."""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import stage as r38

R38 = {
    "166.667": "7d3849aacb83e41b3cb11d946bad54c72b0ceec2a2ca1454aceec8d0a60ec547",
    "200": "dbb58cf603736ca0773ea152151830b05fd845fb00479f58dacdd3f47646a3c9",
}


def read_sums(directory):
    return {name: sha for sha, name in
            (line.split(maxsplit=1) for line in (directory / "SHA256SUMS").read_text().splitlines())}


def require_sha(path, expected):
    if r38.digest(path) != expected:
        raise ValueError(f"SHA-256 mismatch for {path.name}")


def select_inputs(stage, tier):
    require_sha(HERE / "inputs.json", "76b207c9b73387517986e51fd1f08322c8c5c95eb0884cd7b53b8d1eb5de46a0")
    inputs = json.loads((HERE / "inputs.json").read_text())
    selected = {}
    for name, entry in inputs.items():
        rtl = stage / "rtl" / name
        require_sha(rtl, entry["scalar_sha256"])
        patch = HERE / (entry["author_file"] + ".patch")
        require_sha(patch, entry["patch_sha256"])
        if tier in entry["tiers"]:
            subprocess.run(["patch", "-s", "-F", "0", "-i", patch, rtl],
                           cwd=stage, check=True, stdin=subprocess.DEVNULL)
            require_sha(rtl, entry["selected_sha256"])
        selected[name] = r38.digest(rtl)
    return selected, inputs


def stage_tier(scalar, out, frequency, tier):
    if out.exists():
        raise FileExistsError(out)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "stage"
        r38.stage(scalar, stage, frequency)
        require_sha(stage / "SHA256SUMS", R38[frequency])
        originals = read_sums(stage)
        selected, inputs = select_inputs(stage, tier)
        meta_path = stage / "source-manifest.json"
        meta = json.loads(meta_path.read_text())
        meta["tier"] = tier
        meta["r38_stage_manifest_sha256"] = R38[frequency]
        meta["tier_inputs_sha256"] = r38.digest(HERE / "inputs.json")
        meta["rtl_input_sha256"].update(selected)
        meta_path.write_text(json.dumps(meta, indent=2) + "\n")
        actual = {str(p.relative_to(stage)): r38.digest(p) for p in sorted(stage.rglob("*"))
                  if p.is_file() and p != stage / "SHA256SUMS"}
        if set(actual) != set(originals):
            raise ValueError("Stage file inventory changed")
        wanted_changes = {"rtl/" + name for name, entry in inputs.items() if tier in entry["tiers"]}
        if {name for name in actual if actual[name] != originals[name]} != wanted_changes | {"source-manifest.json"}:
            raise ValueError("Unexpected stage differences")
        (stage / "SHA256SUMS").write_text("".join(f"{sha}  {name}\n" for name, sha in actual.items()))
        stage.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scalar_stage", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("head_mhz", choices=R38)
    parser.add_argument("tier", choices=("tier1", "tier2"))
    args = parser.parse_args()
    stage_tier(args.scalar_stage.resolve(), args.output.resolve(), args.head_mhz, args.tier)
