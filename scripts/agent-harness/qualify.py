"""Score committed KV attention RTL using an owner-selected evaluator revision."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
FPGA = Path("designs/kv_npu_sram/fpga/kv260")
RTL = [Path("designs/kv_attention/rtl/kv_attention.v"),
       Path("designs/kv_npu_sram/rtl/kv_page_sram.v"),
       Path("designs/kv_npu_sram/rtl/kv_npu_sram.v")]


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args])


def commit(ref):
    return git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def run(command, directory, log):
    with (directory / log).open("w") as stream:
        subprocess.run(command, cwd=directory, stdout=stream, stderr=subprocess.STDOUT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--target", choices=["rtl", "gds", "kv260"], default="rtl")
    parser.add_argument("--board-repo", type=Path, help="Vivado KV260 board definitions")
    parser.add_argument("--state-profile", action="store_true",
                        help="include state counters for the baseline controller family")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.target == "gds" and ROOT / "build" not in out.parents:
        parser.error("GDS campaigns use an output directory under build/")
    if args.target == "kv260" and not (args.board_repo and args.board_repo.is_dir()):
        parser.error("KV260 builds require --board-repo")
    parent, candidate = commit(args.parent), commit(args.candidate)
    changed = set(git("diff", "--name-only", "-z", parent, candidate).decode().split("\0")) - {""}
    if changed - set(map(str, RTL)):
        parser.error(f"candidate changed protected inputs: {sorted(changed - set(map(str, RTL)))}")
    out.mkdir(parents=True, exist_ok=False)
    stage = out / "src"
    stage.mkdir()
    sources = RTL + [FPGA / name for name in ("kv_npu_kv260.v", "kv_npu_kv260_tb.v",
                                                "profile_tb.v", "acceptance.txt", "build.tcl")]
    hashes = {}
    for path in sources:
        data = git("show", f"{candidate if path in RTL else parent}:{path}")
        (stage / path.name).write_bytes(data)
        hashes[str(path)] = hashlib.sha256(data).hexdigest()
    manifest = dict(parent=parent, candidate=candidate, target=args.target, inputs_sha256=hashes)
    (out / "inputs.json").write_text(json.dumps(manifest, indent=2) + "\n")
    flags = ["-DKV_PROFILE_BASELINE_STATES"] if args.state_profile else []
    run(["iverilog", "-g2012", *flags, "-s", "kv_npu_kv260_tb", "-s", "profile_tb",
         "-o", "sim", *sorted(stage.glob("*.v"))], out, "compile.log")
    run(["vvp", "sim", f"+vectors={stage / 'acceptance.txt'}"], out, "replay.log")
    lines = (out / "replay.log").read_text().splitlines()
    expected = [row.split()[1:3] for row in (stage / "acceptance.txt").read_text().splitlines()
                if row.startswith("4 ")]
    rows = [row.split()[1:] for row in lines if row.startswith("PROFILE ")]
    if ([r[:2] for r in rows] != expected or len(rows) != 50 or
            not any(row.startswith("PASS: KV260 RTL bridge matched 50 queries") for row in lines)):
        raise ValueError("incomplete replay or incorrect case identity")
    cycles = {r[0]: int(r[2]) for r in rows if r[0].startswith("gemma_")}
    if len(cycles) != 36 or min(cycles.values()) <= 0:
        raise ValueError("invalid timed Gemma suite")
    manifest["gemma_cycles"] = cycles
    manifest["total_cycles"] = sum(cycles.values())
    if args.target == "kv260":
        run(["vivado", "-mode", "batch", "-nojournal", "-source", stage / "build.tcl",
             "-tclargs", stage, args.board_repo.resolve(), out / "vivado"], out, "vivado.log")
        bit = out / "vivado/kv260-npu.bit"
        manifest["bitstream_sha256"] = hashlib.sha256(bit.read_bytes()).hexdigest()
    elif args.target == "gds":
        harness = ROOT / "scripts/agent-harness/swarm.py"
        campaign = out / "campaign"
        run([sys.executable, harness, "prepare", campaign, "--parent", parent,
             "--candidate", "design=Qualify the committed RTL against the frozen contract."], out, "prepare.log")
        for path in RTL:
            (campaign / "worktrees/design" / path).write_bytes((stage / path.name).read_bytes())
        run([sys.executable, harness, "check", campaign, "design"], out, "gds.log")
        manifest["gds"] = json.loads((campaign / "closure/design/verified.json").read_text())
    (out / "verified.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"{args.target} passed | 50 queries | Gemma cycles {sum(cycles.values())} | {out}")


if __name__ == "__main__":
    main()
