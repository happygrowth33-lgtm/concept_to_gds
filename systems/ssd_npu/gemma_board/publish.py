#!/usr/bin/env python3
"""Write one dashboard measurement per round and CPU configuration."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from collections import defaultdict

p = argparse.ArgumentParser()
p.add_argument("runs", type=Path)
p.add_argument("oracle", type=Path, help="independent check_ollama.py output")
p.add_argument("board_dir", type=Path)
p.add_argument("candidate", help="candidate source commit")
p.add_argument("--bitstream-sha256")
p.add_argument("--pl-qualification-log", type=Path)
args = p.parse_args()
if bool(args.pl_qualification_log) != bool(args.bitstream_sha256):
    p.error("PL publishing requires the qualification stderr and bitstream hash together")
if not re.fullmatch(r"[0-9a-f]{40}", args.candidate):
    p.error("candidate needs a full Git SHA")
if args.bitstream_sha256 and not re.fullmatch(r"[0-9a-f]{64}", args.bitstream_sha256):
    p.error("expected a full bitstream SHA256")
args.board_dir.mkdir(parents=True, exist_ok=True)
source = Path(__file__).resolve().parent
oracle = json.loads(args.oracle.read_text())["prompts"]
prompts = json.loads((source/"prompts.json").read_text())
args.board_dir.mkdir(parents=True, exist_ok=True)
def verify_tokens(item, name):
    expected = oracle[name]["response"]
    if not (item["prompt_ids"][0] == 2 and expected["response"].encode().hex() == item["delivered_hex"] and
            expected["context"] == item["prompt_ids"][1:] + item["output_ids"] and
            expected["eval_count"] == len(item["output_ids"]) == 16 and not item["eog"] and
            expected["done_reason"] == "length" and expected["prompt_eval_count"] == len(item["prompt_ids"])):
        raise ValueError(f"oracle failed: {name}")


def read_counters(path, verified):
    lines = [s for s in path.read_text().splitlines() if s.startswith("KV260_DOT")]
    if verified is None:
        if lines:
            raise ValueError("CPU control reports active offload")
        return None
    rule = (r"KV260_DOT tensor=blk\.0\.attn_q\.weight row=0 rows=16 blocks=320 "
            r"hardware_blocks=320 row_wall_ns=([1-9][0-9]*) verified_rows=" + str(verified) +
            r" transfers=6723")
    if len(lines) != 1 or not re.fullmatch(rule, lines[0]):
        raise ValueError(f"hardware activity mismatch: {path}")
    return lines[0]


controls = {}
qualification = None
if args.bitstream_sha256:
    qresult = json.loads(args.pl_qualification_log.with_suffix(".json").read_text())
    verify_tokens(qresult, "short")
    qualification = dict(result=qresult, counters=read_counters(args.pl_qualification_log, 16))
    for line in (args.runs.parent / "controls.jsonl").read_text().splitlines():
        item = json.loads(line)
        name, rnd, threads = item["prompt"], item["round"], item["threads"]
        verify_tokens(item, name)
        if item["role"] != "control" or item["exact_tokens_pass"] is not True:
            raise ValueError("bad matched control")
        read_counters(args.runs.parent / f"control-{rnd}-{name}-t{threads}.stderr", None)
        key = (threads,rnd,name)
        if key in controls:
            raise ValueError("duplicate control")
        controls[key] = item
rows = defaultdict(list)
for line in args.runs.read_text().splitlines():
    item = json.loads(line)
    name, rnd, threads = item["prompt"], item["round"], item["threads"]
    verify_tokens(item, name)
    if item["role"] != "timed" or item["exact_tokens_pass"] is not True:
        raise ValueError("bad timed run")
    if args.bitstream_sha256:
        item["matched_control"] = controls.pop((threads,rnd,name))
        item["counters"] = read_counters(args.runs.parent / f"timed-{rnd}-{name}-t{threads}.stderr", 0)
    rows[threads,rnd].append(item)
if controls:
    raise ValueError("unpaired CPU controls")
contract_digest = hashlib.sha256((source / "contract.json").read_bytes()).hexdigest()
for (threads, round_id), group in rows.items():
    if [x["prompt"] for x in group] != list(prompts):
        raise ValueError("missing a complete ordered two-prompt pair")
    backend = "cpu+pl" if args.bitstream_sha256 else "cpu"
    tag = f"gemma-{args.candidate[:8]}-{backend}-t{threads}-r{round_id}"
    evidence = {"runs": group, "external_oracle": {x:oracle[x]["response"] for x in prompts}}
    if qualification:
        evidence["hardware_qualification"] = qualification
    raw = (json.dumps(evidence, indent=2) + "\n").encode()
    summary = dict(board="KV260", model="Gemma 3 270M", boundary="prompt_to_final_delivery",
                   exact_tokens_pass=True, execution=backend, candidate=args.candidate,
                   output_tokens=sum(len(x["output_ids"]) for x in group),
                   elapsed_s=sum(x["elapsed_s"] for x in group),
                   measured_at=group[-1]["measured_at"], contract_sha256=contract_digest,
                   evidence_sha256=hashlib.sha256(raw).hexdigest())
    if args.bitstream_sha256:
        summary["bitstream_sha256"] = args.bitstream_sha256
    for ext, data in [("log",raw),("json",(json.dumps(summary,indent=2)+"\n").encode())]:
        dest = args.board_dir / f"{tag}.{ext}"
        tmp = dest.with_suffix(f".{ext}.tmp")
        tmp.write_bytes(data)
        tmp.replace(dest)
