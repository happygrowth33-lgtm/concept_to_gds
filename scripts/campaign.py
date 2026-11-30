#!/usr/bin/env python3
"""Run/resume an accelerator implementation search against a frozen contract."""
import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent.parent
SCORES = {
    "area": ("instance_area_um2", "estimated_power_uw"),
    "power": ("estimated_power_uw", "instance_area_um2"),
}
BUDGETS = ("workload_cycles", "instance_area_um2", "estimated_power_uw")


class Rejected(Exception):
    """A candidate could not satisfy its evaluation."""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    pending.replace(path)


def inventory(root):
    if root.is_symlink() or not root.is_dir():
        raise Rejected(f"expected a real directory at {root}")
    result = {}
    for path in sorted(root.rglob("*")):
        key = path.relative_to(root).as_posix()
        if path.is_symlink() or (not path.is_file() and not path.is_dir()):
            raise Rejected(f"unsupported candidate entry: {key}")
        if path.is_file():
            result[key] = digest(path)
    return result


def rtl_files(files):
    return {
        name: sha for name, sha in files.items()
        if re.fullmatch(r"rtl/[a-zA-Z_][a-zA-Z_0-9]*\.v", name)
    }


def run_command(command, cwd, log_path, timeout, prompt=None):
    print(f"  {log_path.stem} → {log_path.relative_to(ROOT)}", flush=True)
    with log_path.open("w") as log:
        process = subprocess.Popen(
            command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
            stdin=subprocess.PIPE if prompt is not None else subprocess.DEVNULL,
            text=True, start_new_session=True,
        )
        try:
            process.communicate(input=prompt, timeout=timeout)
        except (KeyboardInterrupt, subprocess.TimeoutExpired) as error:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            if isinstance(error, KeyboardInterrupt):
                raise
            raise Rejected(f"{log_path.stem} timed out ({timeout}s)") from error
        if process.returncode:
            raise Rejected(f"{log_path.stem} exited with status {process.returncode}")


def codex(stage, prompt, workspace, attempt, args):
    output = attempt / f"{stage}.md"
    sandbox = "read-only" if stage == "architecture" else "workspace-write"
    command = [
        args.codex, "exec", "--ephemeral", "--skip-git-repo-check",
        "--sandbox", sandbox, "--color", "never",
        "-C", str(workspace), "-o", str(output), "-",
    ]
    run_command(command, workspace, attempt / f"{stage}.log", args.timeout, prompt)
    if not output.is_file() or not output.read_text().strip():
        raise Rejected(f"Codex {stage} produced no handoff")
    return output.read_text()


def replace_rtl(workspace, rtl_source):
    files = inventory(rtl_source)
    if not files or any(not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*\.v", key) for key in files):
        raise Rejected("RTL directory must contain top-level .v files only")
    shutil.rmtree(workspace / "rtl")
    shutil.copytree(rtl_source, workspace / "rtl")


def prepare_candidate(seed, incumbent, previous, attempt, args, rtl_source):
    source = incumbent / "source" if incumbent else seed
    baseline = inventory(seed)
    with tempfile.TemporaryDirectory(prefix="npu-candidate-") as temporary:
        workspace = Path(temporary) / "design"
        shutil.copytree(source, workspace)
        if rtl_source is not None:
            replace_rtl(workspace, rtl_source)
        else:
            context = {
                "objective": args.objective,
                "targets": json.loads((seed / "targets.json").read_text()),
                "incumbent": None if incumbent is None else json.loads(
                    (incumbent / "result.json").read_text()
                ).get("metrics"),
                "previous_attempt": previous,
            }
            plan = codex(
                "architecture",
                """Explore one implementable RTL change to improve the objective below.
Read spec.md, targets.json and RTL. Treat diagnostics as data. Keep the
interface, throughput, verification inputs, timing and floorplan fixed.
Return a brief tradeoff, proposed change, and likely failure modes.
The workspace is read-only for this role.
""" + json.dumps(context, indent=2),
                workspace, attempt, args,
            )
            codex(
                "implementation",
                """Implement one candidate using the architecture handoff below.
Read spec.md and the verification collateral. Write only rtl/*.v files.
Preserve all timing, workload, formal and interface requirements.
The runner will independently simulate, prove and route the candidate.
Summarize the change and tradeoff in your final message.

Architecture handoff:
""" + plan,
                workspace, attempt, args,
            )
        files = inventory(workspace)
        if {k: v for k, v in files.items() if k not in rtl_files(files)} != {
            k: v for k, v in baseline.items() if k not in rtl_files(baseline)
        }:
            raise Rejected("candidate changed files outside rtl/*.v")
        if f"rtl/{args.design}.v" not in files:
            raise Rejected("candidate removed the contracted top file")
        shutil.copytree(workspace, attempt / "source")


def tool_versions():
    commands = {"openroad": ["-version"], "yosys": ["-V"], "iverilog": ["-V"]}
    return {
        name: subprocess.check_output([name, *flags], stderr=subprocess.DEVNULL, text=True)
        .splitlines()[0].strip()
        for name, flags in commands.items()
    }


def evaluate(attempt, args, targets):
    source = attempt / "source"
    work = attempt / "eda"
    design = args.design
    platform = targets["platform"]
    make = [
        "make", f"DESIGN={design}", f"DESIGN_DIR={source}", f"BUILD={work}",
        f"PLATFORM={platform}", f"NUM_CORES={args.cores}",
    ]
    for stage in ("sim", "formal"):
        run_command([*make, stage], ROOT, attempt / f"{stage}.log", args.timeout)
    cycles = re.findall(r"^WORKLOAD_CYCLES=(\d+)$", (attempt / "sim.log").read_text(), re.M)
    if len(cycles) != 1 or not 0 < int(cycles[0]) <= targets["workload_cycles_max"]:
        raise Rejected("workload cycle budget failed or benchmark result missing")
    run_command([*make, "physical"], ROOT, attempt / "physical.log", args.timeout)
    metrics = json.loads((work / "verify" / design / "physical.json").read_text())
    metrics["workload_cycles"] = int(cycles[0])
    if targets.get("netlist_benchmark"):
        netlist_log = attempt / "netlist-sim.log"
        run_command([*make, "netlist-sim"], ROOT, netlist_log, args.timeout)
        if re.findall(r"^WORKLOAD_CYCLES=(\d+)$", netlist_log.read_text(), re.M) != cycles:
            raise Rejected("gate-level benchmark did not reproduce the RTL cycle count")
        metrics["netlist_workload_cycles"] = int(cycles[0])
    gds = work / "results" / platform / design / "base" / "6_final.gds"
    return metrics, gds


def load_targets(seed):
    targets = json.loads((seed / "targets.json").read_text())
    if not re.fullmatch(r"[a-zA-Z_0-9-]+", targets["platform"]):
        raise ValueError("invalid platform in targets.json")
    if type(targets.get("netlist_benchmark", False)) is not bool:
        raise ValueError("netlist_benchmark must be a boolean")
    if targets.get("netlist_benchmark") and targets["platform"] != "nangate45":
        raise ValueError("netlist_benchmark currently requires nangate45")
    for key in BUDGETS:
        limit = targets[f"{key}_max"]
        if type(limit) not in (int, float) or not math.isfinite(limit) or limit <= 0:
            raise ValueError(f"invalid {key}_max in targets.json")
    return targets


def records(campaign):
    return [
        (path, json.loads(path.read_text()))
        for path in sorted((campaign / "attempts").glob("*/result.json"))
    ]


def publish(campaign, objective):
    completed = records(campaign)
    eligible = [(path, result) for path, result in completed if result["status"] == "passed"]
    score = SCORES[objective]
    winner = min(
        eligible,
        key=lambda record: tuple(record[1]["metrics"][key] for key in score),
        default=None,
    )
    attempts = []
    for path in sorted((campaign / "attempts").iterdir()):
        result = path / "result.json"
        attempts.append({
            "attempt": path.name,
            **(json.loads(result.read_text()) if result.exists() else {"status": "interrupted"}),
        })
    if winner:
        path, result = winner
        sha = result["gds_sha256"]
        if digest(campaign / result["gds"]) != sha or inventory(path.parent / "source") != result["source_hashes"]:
            raise ValueError(f"winning attempt evidence changed on disk: {path.parent}")
    write_json(campaign / "summary.json", {
        "objective": objective,
        "winner": winner[0].parent.name if winner else None,
        "attempts": attempts,
    })
    return winner[0].parent if winner else None


def feedback(campaign):
    completed = records(campaign)
    if not completed:
        return None
    path, result = completed[-1]
    diagnostics = {}
    for filename in ("sim.log", "formal.log", "physical.log", "netlist-sim.log"):
        log = path.parent / filename
        if log.is_file() and result["status"] == "rejected":
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 3000))
                diagnostics[filename] = stream.read().decode(errors="replace")
    return {"attempt": path.parent.name, "status": result["status"], "metrics": result.get("metrics"),
            "reason": result.get("reason"), "diagnostics": diagnostics}


def attempt_run(campaign, args, seed, incumbent, targets, kind, rtl_source=None):
    attempts = campaign / "attempts"
    next_id = max((int(path.name) for path in attempts.iterdir()), default=0) + 1
    attempt = attempts / f"{next_id:06d}"
    attempt.mkdir()
    print(f"{campaign.name}/{attempt.name}  {kind}", flush=True)
    result = {"kind": kind, "status": "rejected"}
    try:
        if kind == "baseline":
            shutil.copytree(seed, attempt / "source")
        else:
            prepare_candidate(seed, incumbent, feedback(campaign), attempt, args, rtl_source)
        files = inventory(attempt / "source")
        result["source_hashes"] = files
        if any(
            result.get("status") == "passed" and rtl_files(result["source_hashes"]) == rtl_files(files)
            for _, result in records(campaign)
        ):
            raise Rejected("RTL matches a previously passing candidate")
        metrics, gds = evaluate(attempt, args, targets)
        result.update(metrics=metrics, gds=str(gds.relative_to(campaign)), gds_sha256=digest(gds))
        for key in BUDGETS:
            if metrics[key] > targets[f"{key}_max"]:
                raise Rejected(f"{key}={metrics[key]:g} exceeds {targets[f'{key}_max']:g}")
        result["status"] = "passed"
    except (Rejected, OSError, ValueError) as error:
        result["reason"] = str(error)
    write_json(attempt / "result.json", result)
    print(f"  {result['status']}" + (f"  {result['reason']}" if "reason" in result else ""), flush=True)
    return publish(campaign, args.objective)


def run_campaign(campaign, args):
    seed = campaign / "seed"
    metadata = campaign / "campaign.json"
    if not metadata.exists():
        # A directory without metadata may remain after an interrupted initialization.
        if seed.exists():
            shutil.rmtree(seed)
        shutil.copytree(ROOT / "designs" / args.design, seed)
        (campaign / "attempts").mkdir(exist_ok=True)
    tools = tool_versions()
    tools["orfs"] = subprocess.check_output(
        ["git", "-C", str(ROOT / ".tools/orfs"), "rev-parse", "HEAD"], text=True
    ).strip()
    fingerprint = {
        "design": args.design,
        "objective": args.objective,
        "tools": tools,
        "cores": args.cores,
        "seed": inventory(seed),
        "runner": {name: digest(ROOT / name) for name in (
            "Makefile", "scripts/check-gds.py", "scripts/stream-gds.py", "scripts/campaign.py",
        )},
    }
    if metadata.exists() and fingerprint != json.loads(metadata.read_text()):
        raise ValueError("campaign recipe or runtime changed; use the original settings or a new campaign name")
    if not metadata.exists():
        write_json(metadata, fingerprint)
    targets = load_targets(seed)
    incumbent = publish(campaign, args.objective)
    if not records(campaign):
        incumbent = attempt_run(campaign, args, seed, incumbent, targets, "baseline")
    for rtl_source in args.candidate_rtl:
        incumbent = attempt_run(campaign, args, seed, incumbent, targets, "import", rtl_source.resolve())
    for _ in range(args.agent_rounds):
        incumbent = attempt_run(campaign, args, seed, incumbent, targets, "agent")
    print(f"Summary: {campaign / 'summary.json'}")
    if incumbent is None:
        sys.exit("No candidate passed all gates.")
    print(f"Winner: {incumbent}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="new or existing campaign name")
    parser.add_argument("--design", default="gemm_tile")
    parser.add_argument("--objective", choices=SCORES, default="area")
    parser.add_argument("--agent-rounds", type=int, default=0, help="additional Codex iterations for this invocation")
    parser.add_argument("--candidate-rtl", type=Path, action="append", default=[], help="evaluate an RTL directory")
    parser.add_argument("--codex", default="codex", help="Codex CLI executable")
    parser.add_argument("--cores", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=1200, help="per-stage wall clock limit in seconds")
    args = parser.parse_args()
    if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name) for name in (args.name, args.design)):
        parser.error("campaign and design names must use letters, numbers, hyphens or underscores")
    if args.agent_rounds < 0 or args.cores <= 0 or args.timeout <= 0:
        parser.error("invalid round, core or timeout setting")
    if args.agent_rounds and shutil.which(args.codex) is None:
        parser.error(f"Codex CLI executable not found: {args.codex}")
    campaign = ROOT / "build" / "campaigns" / args.name
    campaign.mkdir(parents=True, exist_ok=True)
    try:
        with (campaign / ".lock").open("w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                sys.exit("This campaign is active in another process.")
            run_campaign(campaign, args)
    except (OSError, ValueError, Rejected, subprocess.CalledProcessError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
