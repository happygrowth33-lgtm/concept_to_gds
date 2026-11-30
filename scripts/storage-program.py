#!/usr/bin/env python3
"""Freeze, execute, and independently close a storage concept-to-GDS program."""
import argparse
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from acceptance.storage_trace import load_scenario, score
from campaign import ROOT, SCORES, Rejected, digest, inventory, rtl_files, run_command, write_json


DESIGN = "storage_filter"
ACCEPTANCE_FILES = (
    "scripts/storage-program.py", "scripts/acceptance/storage_trace.py",
    "scripts/acceptance/storage_replay_tb.v",
)
BUILD_FILES = (
    "Makefile", "scripts/campaign.py", "scripts/check-gds.py", "scripts/stream-gds.py",
)
RELEASE_FILES = ("6_final.gds", "6_final.v", "6_final.sdc", "6_final.def", "6_final.spef")


def read_json(path):
    return json.loads(path.read_text())


def checker_hashes():
    return {name: digest(ROOT / name) for name in ACCEPTANCE_FILES}


def read_plan(path):
    plan = read_json(path)
    if plan["design"] != DESIGN or plan["scope"] != "research_gds":
        raise ValueError("this runner supports storage_filter research GDS closure")
    if plan["objective"] not in SCORES or not plan["concept"].strip() or not plan["boundary"].strip():
        raise ValueError("concept, design boundary, and ranking objective are required")
    files, scenarios = {}, {}
    for case in plan["holdout"]:
        name, filename = case["name"], case["file"]
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", name) or name in scenarios:
            raise ValueError("holdout workload names must be unique lowercase identifiers")
        if not re.fullmatch(r"[A-Za-z0-9_-]+\.json", filename):
            raise ValueError("holdout file must be a JSON file next to the plan")
        source = path.parent / filename
        scenarios[name] = load_scenario(case, source)
        files[filename] = digest(source)
    if not scenarios:
        raise ValueError("at least one holdout workload is required")
    return plan, scenarios, {"plan_sha256": digest(path), "traces": files}


@contextmanager
def locked(path):
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError(f"active operation holds {path}") from error
        yield


def freeze(program, campaign, plan_path):
    if (program / "freeze.json").exists() or campaign.exists():
        raise ValueError("use a new program name to freeze a new concept")
    if plan_path.is_relative_to(ROOT / "designs"):
        raise ValueError("place the acceptance plan and holdout outside design source")
    plan, _, holdout = read_plan(plan_path)
    seed = inventory(ROOT / "designs" / DESIGN)
    write_json(program / "freeze.json", {
        "schema": 1, "design": DESIGN, "scope": plan["scope"], "objective": plan["objective"],
        "concept": plan["concept"], "boundary": plan["boundary"],
        "seed": seed, "acceptance": checker_hashes(), "holdout": holdout,
        "runner": {name: digest(ROOT / name) for name in BUILD_FILES},
    })
    print(f"Frozen concept and holdout digests: {program / 'freeze.json'}")


def execute(program, campaign, agent_rounds, sweep):
    frozen = read_json(program / "freeze.json")
    if (program / "release").exists():
        raise ValueError("program is closed; freeze a new program for more exploration")
    if any(digest(ROOT / name) != sha for name, sha in frozen["runner"].items()):
        raise ValueError("frozen build runner changed")
    source = campaign / "seed" if campaign.exists() else ROOT / "designs" / DESIGN
    if inventory(source) != frozen["seed"]:
        raise ValueError("design differs from the frozen concept")
    command = [
        sys.executable, str(ROOT / "scripts/campaign.py"), campaign.name, "--design", DESIGN,
        "--objective", frozen["objective"], "--agent-rounds", str(agent_rounds),
    ]
    if sweep:
        command.extend(("--candidate-rtl", str(source / "variants/pipelined")))
    subprocess.run(command, cwd=ROOT, check=True)


def frozen_plan(program, plan_path):
    frozen = read_json(program / "freeze.json")
    if checker_hashes() != frozen["acceptance"]:
        raise ValueError("frozen acceptance checker changed")
    _, scenarios, holdout = read_plan(plan_path)
    if holdout != frozen["holdout"]:
        raise ValueError("acceptance plan or holdout data differs from freeze")
    return frozen, scenarios


def checked_source(candidate, source, frozen):
    observed = inventory(source)
    if observed != candidate["source_hashes"]:
        raise ValueError("candidate source differs from the built snapshot")
    mutable = rtl_files(observed)
    baseline = frozen["seed"]
    if {key: value for key, value in observed.items() if key not in mutable} != {
        key: value for key, value in baseline.items() if key not in rtl_files(baseline)
    }:
        raise ValueError("candidate changed frozen files outside RTL source")


def replay(candidate, campaign, frozen, scenarios, output):
    attempt = campaign / "attempts" / candidate["attempt"]
    source = attempt / "source"
    checked_source(candidate, source, frozen)
    gds = campaign / candidate["gds"]
    if digest(gds) != candidate["gds_sha256"]:
        raise ValueError("candidate GDS differs from campaign evidence")
    for filename in RELEASE_FILES:
        shutil.copy2(gds.parent / filename, output / filename)
    shutil.copytree(source, output / "source")
    for name in ("sim.log", "formal.log", "physical.log", "netlist-sim.log", "result.json"):
        shutil.copy2(attempt / name, output / f"campaign-{name}")
    verify = attempt / "eda" / "verify" / DESIGN
    shutil.copy2(verify / "functional-cells.v", output / "functional-cells.v")
    shutil.copy2(verify / "formal.log", output / "formal-proof.log")
    for name in ("6_report.json", "5_2_route.json"):
        report = attempt / "eda" / "logs" / "nangate45" / DESIGN / "base" / name
        shutil.copy2(report, output / name)

    results = {}
    for stage, files in (
        ("rtl", sorted((output / "source" / "rtl").glob("*.v"))),
        ("gate", [output / "functional-cells.v", output / "6_final.v"]),
    ):
        executable = output / f"{stage}.vvp"
        bench = ROOT / ACCEPTANCE_FILES[-1]
        command = ["iverilog", "-g2012", "-s", "storage_replay_tb", "-o", str(executable)]
        run_command([*command, *map(str, files), str(bench)], ROOT,
                    output / f"{stage}-compile.log", 120)
        results[stage] = {}
        for name, scenario in scenarios.items():
            stimulus = output / f"{name}.stim"
            scenario.stimulus(stimulus)
            log = output / f"{name}-{stage}.log"
            run_command(["vvp", str(executable), f"+stimulus={stimulus}"], ROOT, log, 120)
            results[stage][name] = score(scenario, log)
    if results["rtl"] != results["gate"]:
        raise ValueError("independent RTL and gate holdout metrics differ")
    return results["gate"]


def close(program, campaign, plan_path):
    frozen, scenarios = frozen_plan(program, plan_path)
    if (program / "release").exists():
        raise ValueError("release already closed; rerun verify against its saved traces")
    with locked(campaign / ".lock"):
        recipe = read_json(campaign / "campaign.json")
        if any(recipe[key] != frozen[key] for key in ("runner", "objective", "seed", "design")):
            raise ValueError("campaign recipe differs from concept freeze")
        build_tools = recipe["tools"]
        iverilog = subprocess.check_output(["iverilog", "-V"], stderr=subprocess.DEVNULL, text=True)
        if iverilog.splitlines()[0].strip() != build_tools["iverilog"]:
            raise ValueError("replay simulator differs from the build")
        summary = read_json(campaign / "summary.json")
        with tempfile.TemporaryDirectory(prefix=".close-", dir=program) as tmp:
            pending = Path(tmp) / "release"
            pending.mkdir()
            shutil.copy2(program / "freeze.json", pending / "freeze.json")
            shutil.copy2(campaign / "summary.json", pending / "campaign-summary.json")
            shutil.copy2(campaign / "campaign.json", pending / "campaign-recipe.json")
            for name in ACCEPTANCE_FILES:
                target = pending / "checker" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, target)
            candidates = {}
            for candidate in summary["attempts"]:
                if candidate["status"] != "passed":
                    continue
                name = candidate["attempt"]
                output = pending / name
                output.mkdir()
                try:
                    workloads = replay(candidate, campaign, frozen, scenarios, output)
                    candidates[name] = {
                        "status": "passed", "holdout": workloads, "physical": candidate["metrics"],
                        "gds_sha256": candidate["gds_sha256"],
                    }
                except (Rejected, ValueError) as error:
                    candidates[name] = {"status": "rejected", "reason": str(error)}
                print(f"  {name}: {candidates[name]['status']}", flush=True)
            passing = [name for name, data in candidates.items() if data["status"] == "passed"]
            if not passing:
                # Keep failing traces for diagnosis while leaving closure retryable.
                failure = Path(tempfile.mkdtemp(prefix="failed-close-", dir=program))
                write_json(pending / "failures.json", candidates)
                pending.rename(failure / "evidence")
                raise ValueError(f"no candidate passed independent closure; evidence: {failure}")
            winner = min(passing, key=lambda name: tuple(
                candidates[name]["physical"][key] for key in SCORES[frozen["objective"]]
            ))
            write_json(pending / "release.json", {
                "schema": 1, "scope": frozen["scope"], "objective": frozen["objective"],
                "freeze_sha256": digest(program / "freeze.json"),
                "campaign_sha256": digest(campaign / "summary.json"),
                "development_winner": summary["winner"], "winner": winner, "tools": build_tools,
                "replay_python": sys.version.split()[0],
                "candidates": candidates, "files": inventory(pending),
            })
            pending.rename(program / "release")
    print(f"Closed {winner}: {program / 'release' / 'release.json'}")


def verify(program, plan_path):
    frozen, scenarios = frozen_plan(program, plan_path)
    release = program / "release"
    manifest = read_json(release / "release.json")
    if manifest["freeze_sha256"] != digest(program / "freeze.json") or manifest["scope"] != frozen["scope"]:
        raise ValueError("release identity disagrees with freeze")
    files = inventory(release)
    del files["release.json"]
    if files != manifest["files"]:
        raise ValueError("release file hashes differ from the closure record")
    if digest(release / "freeze.json") != manifest["freeze_sha256"]:
        raise ValueError("embedded concept differs from closure")
    if any(digest(release / "checker" / name) != sha for name, sha in frozen["acceptance"].items()):
        raise ValueError("embedded checker differs from freeze")
    if digest(release / "campaign-summary.json") != manifest["campaign_sha256"]:
        raise ValueError("release campaign summary disagrees with closure")
    for name, data in manifest["candidates"].items():
        if data["status"] != "passed":
            continue
        for workload, scenario in scenarios.items():
            for stage in ("rtl", "gate"):
                observed = score(scenario, release / name / f"{workload}-{stage}.log")
                if observed != data["holdout"][workload]:
                    raise ValueError(f"{name}/{workload}/{stage} metrics differ from closure")
    winner = manifest["winner"]
    if not winner or manifest["candidates"][winner]["status"] != "passed":
        raise ValueError("winner lacks accepted holdout evidence")
    selected = min(
        (name for name, data in manifest["candidates"].items() if data["status"] == "passed"),
        key=lambda name: tuple(manifest["candidates"][name]["physical"][key]
                               for key in SCORES[frozen["objective"]]),
    )
    if selected != winner or manifest["objective"] != frozen["objective"]:
        raise ValueError("winner disagrees with the frozen ranking objective")
    if digest(release / winner / "6_final.gds") != manifest["candidates"][winner]["gds_sha256"]:
        raise ValueError("winner layout changed")
    print(f"Verified {winner}: release files and saved holdout traces")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "run", "close", "verify"))
    parser.add_argument("name")
    parser.add_argument("--plan", type=Path, help="owner-supplied concept and holdout inputs")
    parser.add_argument("--agent-rounds", type=int, default=0)
    parser.add_argument("--sweep", action="store_true", help="evaluate the bundled pipelined alternative")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.name):
        parser.error("invalid program name")
    if args.action != "run" and (args.plan is None or args.agent_rounds or args.sweep):
        parser.error("freeze, close, and verify require --plan; run accepts --agent-rounds and --sweep")
    if args.action == "run" and (args.plan is not None or args.agent_rounds < 0):
        parser.error("run takes a nonnegative agent budget and does not read the holdout plan")
    program = ROOT / "build" / "storage-programs" / args.name
    campaign = ROOT / "build" / "campaigns" / args.name
    try:
        if args.action == "freeze":
            program.mkdir(parents=True, exist_ok=True)
        with locked(program / ".lock"):
            if args.action == "freeze":
                freeze(program, campaign, args.plan.resolve())
            elif args.action == "run":
                execute(program, campaign, args.agent_rounds, args.sweep)
            elif args.action == "close":
                close(program, campaign, args.plan.resolve())
            else:
                verify(program, args.plan.resolve())
    except (OSError, ValueError, KeyError, Rejected, subprocess.CalledProcessError) as error:
        parser.exit(1, f"storage program: {error}\n")


if __name__ == "__main__":
    main()
