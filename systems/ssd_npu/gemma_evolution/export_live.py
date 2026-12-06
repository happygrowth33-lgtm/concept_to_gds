#!/usr/bin/env python3
"""Feed actual SW proposal costs and qualified paired board observations to the existing monitor."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

p = argparse.ArgumentParser()
p.add_argument("campaign", type=Path)
p.add_argument("monitor", type=Path)
a = p.parse_args()
here = Path(__file__).resolve().parent
cpu = here.parent/"gemma_board"
load = lambda x: json.loads(x.read_text())
def put(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(content)
    tmp.replace(path)
genesis = load(a.campaign/"campaign.json")["genesis"]
for g in sorted((a.campaign/"generations").glob("g*")):
    metrics = list((g/"meter").glob("*/metrics.json"))
    for metric in metrics:
        m = load(metric)
        put(a.monitor/"meter"/m["run_id"]/"metrics.json", metric.read_bytes())
    result = g/"result.json"
    if not result.is_file():
        continue
    r = load(result)
    ev = g/r["evaluator_evidence"]
    board = ev/"board.json"
    if not r["summary"]["oracle_pass"]:
        continue
    if hashlib.sha256(board.read_bytes()).hexdigest() != load(ev/"verdict.json")["output_sha256"]:
        raise ValueError("archived evaluator digest mismatch")
    rows = [dict(x, role="timed", exact_tokens_pass=True) for x in load(board)["rows"]
            if x["arm"]=="candidate" and x["round"]]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"candidate.jsonl"
        path.write_text("".join(json.dumps(x)+"\n" for x in rows))
        subprocess.run([sys.executable, str(cpu/"publish.py"), str(path), str(cpu/"evidence/ollama.json"),
                        str(a.monitor/"board-runs"), r["candidate"]], check=True)
    if metrics and r["proposal_source"] != "deterministic_fallback":
        rates = r["summary"]["candidate"]["rates"]
        mid = sorted(rates)[len(rates)//2]
        rnd = rates.index(mid)+1
        m = load(metrics[0])
        info = dict(run_id=m["run_id"], candidate=r["candidate"], harness=genesis, round=g.name,
                    board_run=f"gemma-{r['candidate'][:8]}-cpu-t4-r{rnd}")
        put(a.monitor/"meter"/m["run_id"]/"attribution.json", (json.dumps(info)+"\n").encode())
