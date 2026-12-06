#!/usr/bin/env python3
"""Propose one inherited software genome, run its board evaluator and advance a scoped Git ref."""
import argparse
import fcntl
import itertools
import json
import os
from pathlib import Path
import re
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import uuid

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "scripts/agent-harness"))
import meter

GENOME = "systems/ssd_npu/gemma_evolution/genome.json"
PREFIX = "refs/heads/experiment/kv260-lineage-"
CHAMPION = PREFIX + "champion"
ZERO = "0" * 40
OPTIONS = {"sampler": ["direct", "neon", "native"], "ubatch": [16, 8, 32, 128],
           "flash": ["off", "on", "auto"], "batch_threads": [3, 2, 4],
           "cpu_tuning": ["a53", "generic"]}
PROVIDERS = ["claude", "codex", "agy"]


def git(*args, data=None, env=None):
    return subprocess.check_output(["git", "-C", REPO, *args], input=data, text=True, env=env).strip()


def ref(name):
    p = subprocess.run(["git", "-C", REPO, "show-ref", "--verify", "--quiet", name])
    if p.returncode == 1:
        return None
    p.check_returncode()
    return git("rev-parse", name)


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    meter.atomic_write(path, value)


def object_json(commit, path):
    return json.loads(git("show", f"{commit}:{path}"))


def profile(genesis):
    content = git("show", genesis + ":systems/ssd_npu/gemma_board/evidence/runs.jsonl")
    runs = [r for line in content.splitlines() if (r := json.loads(line))["threads"] == 4]
    if any(r["exact_tokens_pass"] is not True for r in runs):
        raise ValueError("unverified Genesis measurement")
    rates = []
    for n, group in itertools.groupby(sorted(runs, key=lambda r: r["round"]), key=lambda r: r["round"]):
        g = list(group)
        rates.append(sum(len(r["output_ids"]) for r in g) / sum(r["elapsed_s"] for r in g))
    return {"genesis_median_tokens_s": statistics.median(rates), "round_rates": rates,
            "prompt_times": [{k: r[k] for k in ("prompt", "round", "ttft_s", "prefill_s", "elapsed_s")}
                             for r in runs]}


def candidate_commit(parent, genome, num):
    with tempfile.TemporaryDirectory(prefix="kv260-index-") as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        git("read-tree", parent, env=env)
        blob = git("hash-object", "-w", "--stdin", data=json.dumps(genome, indent=2) + "\n")
        git("update-index", "--cacheinfo", "100644", blob, GENOME, env=env)
        tree = git("write-tree", env=env)
    return git("commit-tree", tree, "-p", parent, "-m", f"Evaluate KV260 software generation {num}")


def reply_text(provider, stdout):
    if provider == "codex":
        replies = []
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            item = event.get("item", {})
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                replies.append(item["text"])
        return replies[-1] if replies else ""
    raw = json.loads(stdout)
    return raw.get("result" if provider == "claude" else "response", "")


def propose(intent, directory, timeout):
    provider = intent["provider"]
    model = os.getenv("KV260_MODEL_" + provider.upper())
    ask = ("Choose one allowed change for this Gemma KV260 software runtime experiment. "
           "The objective is warm batch-1 end-to-end output tokens/s with exact token agreement. "
           "Return only one JSON object with field, value, hypothesis (a short sentence). "
           "Use the paired round results and bottleneck profile below. Only accepted changes are inherited. "
           "You cannot change the benchmark, evaluator or hardware.\n" + json.dumps(intent))
    (directory / "prompt.txt").write_text(ask + "\n")
    run_id = uuid.uuid4().hex
    record = meter.new_record(run_id, "experiment", provider, model)
    record.update(round_id=str(intent["generation"]), candidate=intent["parent"],
                  role="proposer", cohort="kv260-cpu-lineage")
    metric_path = directory / "meter" / run_id / "metrics.json"
    write(metric_path, record)
    start = time.monotonic()
    output, status, code = "", "failed", None
    why = ""
    argv, stdin = meter.cli(provider, model, ask, timeout)
    try:
        with tempfile.TemporaryDirectory(prefix="kv260-proposer-") as cwd:
            p = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True, start_new_session=True)
            try:
                output, _ = p.communicate(stdin, timeout=timeout)
                status = "completed" if p.returncode == 0 else "failed"
            except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
                os.killpg(p.pid, signal.SIGKILL)
                output, _ = p.communicate()
                if isinstance(exc, KeyboardInterrupt):
                    raise
                status = "timeout"
            code = p.returncode
    except OSError as exc:
        why = type(exc).__name__
    record.update(meter.parse_output(provider, output, model))
    if record["provider_error"]:
        status = "failed"
    record.update(status=status, exit_code=code, elapsed_s=round(time.monotonic()-start,3),
                  finished_at=meter.utc_now())
    write(metric_path, record)
    legal = intent["allowed"]
    choice = None
    if status == "completed":
        try:
            answer = reply_text(provider, output).strip()
            answer = re.sub(r"^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$", "", answer)
            parsed = json.loads(answer)
            pair = {"field": parsed["field"], "value": parsed["value"]}
            if pair in legal and isinstance(parsed["hypothesis"], str) and parsed["hypothesis"].strip():
                choice = {**pair, "hypothesis": parsed["hypothesis"][:1200], "source": provider}
            else:
                why = "proposal outside permitted mutations"
        except (ValueError, KeyError, TypeError, AttributeError):
            why = "no valid JSON proposal"
    if choice is None:
        choice = {**legal[0], "source":"deterministic_fallback", "reason":why or status,
                  "hypothesis":"Screen the next untried single-field change in predefined order."}
    return {**choice, "metrics": record}


def evaluation(directory, root, n, timeout):
    for attempt in itertools.count(1):
        out = directory / f"evaluation-{attempt:02}"
        verdict = out / "verdict.json"
        if verdict.exists():
            result = read(verdict)
            if type(result.get("promote")) is not bool or not isinstance(result.get("summary"), dict):
                raise ValueError(f"invalid evaluator decision in {verdict}")
            return result, out.name
        if not out.exists():
            argv = [sys.executable, str(HERE / "evaluate.py"), "--campaign", str(root),
                    "--generation", str(n), "--parent-config", str(directory/"parent.json"),
                    "--candidate-config", str(directory/"candidate.json"), "--out", str(out)]
            # The evaluator owns its output directory. Preserve partial runs when retrying.
            with (directory/f"{out.name}.log").open("w") as trace:
                subprocess.run(argv, stdout=trace, stderr=subprocess.STDOUT, timeout=timeout, check=True)
            if not verdict.is_file():
                raise RuntimeError(f"evaluator exited without {verdict}")
            result = read(verdict)
            if type(result.get("promote")) is not bool or not isinstance(result.get("summary"), dict):
                raise ValueError(f"invalid evaluator decision in {verdict}")
            return result, out.name


def run(args):
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    base = git("rev-parse", "--verify", args.genesis + "^{commit}")
    if args.genesis != base:
        raise ValueError("--genesis must be the full frozen commit SHA")
    original = object_json(base, GENOME)
    prior = object_json(base, str(Path(GENOME).with_name("prior.json")))
    if set(original) != set(OPTIONS) or any(v not in OPTIONS[k] for k,v in original.items()):
        raise ValueError("unexpected root genome")
    config = root / "campaign.json"
    if config.exists():
        if read(config)["genesis"] != base:
            raise ValueError("campaign already belongs to another genesis")
    else:
        if ref(CHAMPION) not in (None,base):
            raise ValueError("existing champion belongs to another campaign; resume original evidence root")
        write(config, {"genesis":base, "baseline":profile(base), "created_at":meter.utc_now()})
    if ref(CHAMPION) is None:
        git("update-ref", CHAMPION, base, ZERO)
    parent, measured = base, read(config)["baseline"]
    history, seen = [], [original]
    new = 0
    for n in itertools.count(1):
        directory = root / "generations" / f"g{n:03}"
        result_path = directory/"result.json"
        if result_path.exists():
            result = read(result_path)
            if result["parent"] != parent or ref(PREFIX + f"g{n}") != result["candidate"]:
                raise ValueError(f"generation {n} lineage mismatch")
        else:
            if new >= args.limit:
                break
            directory.mkdir(parents=True, exist_ok=True)
            genome = object_json(parent, GENOME)
            options = [{"field":k, "value":v} for k,values in OPTIONS.items() for v in values
                       if {**genome, k:v} not in seen]
            if not options:
                break
            # A crash after a successful CAS may have advanced the champion before result.json.
            state = ref(CHAMPION)
            existing_candidate = ref(PREFIX + f"g{n}")
            if state != parent and (not existing_candidate or state != existing_candidate):
                raise ValueError(f"unexpected champion {state}")
            intent = {"generation":n,"parent":parent,"parent_config":genome,"parent_measurement":measured,
                      "prior_experiment":prior,"past":history,"allowed":options,"provider":PROVIDERS[(n-1)%len(PROVIDERS)]}
            intent_path = directory/"intent.json"
            if intent_path.exists() and read(intent_path) != intent:
                raise ValueError(f"changed persisted intent for generation {n}")
            write(intent_path, intent)
            proposal_path = directory/"proposal.json"
            if not proposal_path.exists():
                write(proposal_path, propose(intent, directory, args.cli_timeout))
            proposal = read(proposal_path)
            change = {k:proposal[k] for k in ("field","value")}
            if change not in options:
                raise ValueError("proposal is no longer legal")
            changed = {**genome, change["field"]:change["value"]}
            write(directory/"parent.json", genome)
            write(directory/"candidate.json", changed)
            if not existing_candidate:
                existing_candidate = candidate_commit(parent, changed, n)
                git("update-ref", PREFIX+f"g{n}", existing_candidate, ZERO)
            if (git("rev-parse", existing_candidate+"^") != parent
                    or object_json(existing_candidate, GENOME) != changed
                    or git("diff", "--name-only", parent, existing_candidate) != GENOME):
                raise ValueError("candidate provenance mismatch")
            print(f"G{n} {parent[:10]} -> {existing_candidate[:10]} {change} via {proposal['source']}",flush=True)
            decision, evidence = evaluation(directory, root, n, args.eval_timeout)
            promote = decision["promote"]
            if promote and ref(CHAMPION) == parent:
                git("update-ref", CHAMPION, existing_candidate, parent)
            expected = existing_candidate if promote else parent
            if ref(CHAMPION) != expected:
                raise ValueError("champion differs from evaluator decision")
            result = {"generation":n,"parent":parent,"candidate":existing_candidate,"genome":changed,
                      "mutation":change,"proposal_source":proposal["source"],"promote":promote,
                      "summary":decision["summary"],"evaluator_evidence":evidence,
                      "champion":expected,"finished_at":meter.utc_now()}
            write(result_path, result)
            print(f"G{n} {'promoted' if promote else 'rejected'} {json.dumps(result['summary'])}",flush=True)
            new += 1
        seen.append(result["genome"])
        if result["promote"]:
            parent = result["candidate"]
        side = "candidate" if result["promote"] else "parent"
        fresh_profile = result["summary"].get(side)
        if isinstance(fresh_profile, dict) and fresh_profile.get("median_tps") is not None:
            measured = fresh_profile
        history.append({key:result[key] for key in ("generation","parent","candidate","mutation","promote","summary")})
        write(root/"report.json", {"genesis":base,"champion":parent,"attempted":len(history),
                                   "promoted":sum(h["promote"] for h in history),"generations":history})
    if parent != ref(CHAMPION):
        raise ValueError("local Git champion and campaign evidence disagree")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--genesis", required=True)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--limit", type=int, default=1, help="maximum new attempts per invocation")
    p.add_argument("--cli-timeout", type=int, default=60, help="seconds per proposer")
    p.add_argument("--eval-timeout", type=int, default=900, help="seconds per evaluator")
    args = p.parse_args()
    if not 1 <= args.limit <= 100 or not 1 <= args.cli_timeout <= 600 or not 10 <= args.eval_timeout <= 7200:
        p.error("use limit 1..100, cli-timeout 1..600, eval-timeout 10..7200")
    common = git("rev-parse","--path-format=absolute","--git-common-dir")
    with (Path(common)/"kv260-lineage.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args)
