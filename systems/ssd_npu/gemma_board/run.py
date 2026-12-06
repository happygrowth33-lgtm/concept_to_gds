#!/usr/bin/env python3
"""Run the fixed CPU campaign on the KV260, or use --threads to measure a candidate."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

p = argparse.ArgumentParser()
p.add_argument("--runtime", type=Path, required=True)
p.add_argument("--model", type=Path, required=True)
p.add_argument("--output", type=Path, required=True)
p.add_argument("--reference", type=Path, help="existing CPU reference for a candidate run")
p.add_argument("--threads", type=int, choices=range(1, 5))
p.add_argument("--paired-dot", action="store_true",
               help="interleave PL and CPU controls using the same patched runtime")
args = p.parse_args()
source = Path(__file__).resolve().parent
runtime = args.runtime.resolve()
model = args.model.resolve()
if (args.threads is None) != (args.reference is None):
    p.error("--threads and --reference go together")
if args.paired_dot and (not args.reference or not os.environ.get("KV260_DOT_ROWS")):
    p.error("--paired-dot requires a fixed reference, thread count, and KV260_DOT_ROWS")
if hashlib.sha256(model.read_bytes()).hexdigest() != "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881":
    sys.exit("GGUF identity mismatch")
prompts = json.loads((source / "prompts.json").read_text())
args.output.mkdir(parents=True, exist_ok=False)
env = dict(os.environ, LD_LIBRARY_PATH=str(runtime))

def execute(role, round_id, name, threads):
    tag = f"{role}-{round_id}-{name}-t{threads}"
    run_env = env.copy()
    if role == "control":
        for key in ("KV260_DOT_ROWS", "KV260_DOT_VERIFY"):
            run_env.pop(key, None)
    with (args.output / (tag + ".stderr")).open("wb") as log:
        raw = subprocess.check_output([str(runtime / "client"), str(model), str(threads), prompts[name], "16"],
                                      env=run_env, stderr=log)
    result = dict(json.loads(raw), role=role, round=round_id, prompt=name,
                  measured_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
    if len(result["output_ids"]) != 16 or result["eog"]:
        raise ValueError(f"unexpected early termination for {tag}")
    return result

fields = ["prompt_ids", "output_ids", "delivered_hex", "eog"]
if args.reference:
    reference = json.loads(args.reference.read_text())
else:
    reference = {name: execute("reference", 0, name, 1) for name in prompts}
(args.output / "reference.json").write_text(json.dumps(reference, indent=2) + "\n")
orders = [[1, 2, 4], [2, 4, 1], [4, 1, 2]]
for round_id, order in enumerate(orders, start=1):
    for threads in ([args.threads] if args.threads else order):
        for name in prompts:
            roles = ["timed"]
            if args.paired_dot:
                roles = ["control", "timed"] if round_id % 2 else ["timed", "control"]
            for role in roles:
                result = execute(role, round_id, name, threads)
                result["exact_tokens_pass"] = all(result[key] == reference[name][key] for key in fields)
                records = "controls.jsonl" if role == "control" else "runs.jsonl"
                with (args.output / records).open("a") as out:
                    out.write(json.dumps(result, separators=(",", ":")) + "\n")
                if not result["exact_tokens_pass"]:
                    sys.exit(f"oracle mismatch at round {round_id}, {name}, threads {threads}")
                print(role, round_id, name, threads, f"{16/result['elapsed_s']:.3f} token/s", flush=True)
