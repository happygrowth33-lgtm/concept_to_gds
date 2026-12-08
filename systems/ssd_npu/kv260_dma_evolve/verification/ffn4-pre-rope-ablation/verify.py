"""Verify archived event counts, tokens, clocks, exit codes and trace digests."""
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
score = json.loads((ROOT / "comparison.json").read_text())
evidence = json.loads((ROOT / "baseline-exit.json").read_text())
if evidence["original_runner_exit"] != 2 or evidence["original_simulator_exit"] is not None or evidence["rerun_simulator_exit"] != 0:
    raise ValueError("baseline wrapper and direct rerun exits")
for label in ("baseline", "candidate"):
    folder = ROOT / label
    raw = (folder / "full.csv").read_bytes()
    if hashlib.sha256(raw).hexdigest() != score["trace_sha256"][label]:
        raise ValueError("trace digest")
    if (folder / "full.code").read_text().strip() != "0" or (folder / "full.err").stat().st_size:
        raise ValueError("unclean simulator exit")
    if (folder / "system-revision").read_text().strip() != score[label + "_revision"]:
        raise ValueError("revision")
    cycles, tokens, all_cycles = [], [], []
    summary = []
    for row in csv.reader(raw.decode("ascii").splitlines()):
        if row[0] == "retire":
            all_cycles.append(int(row[-1]))
            if int(row[3]) == 17:
                cycles.append(int(row[-1]))
        elif row[0] == "token":
            tokens.append(int(row[2]))
        elif row[0] == "summary":
            summary.append(tuple(map(int, row[1:])))
    ffn = score["ffn_cycles"][label]
    if (len(cycles), sum(cycles), min(cycles), max(cycles)) != (ffn["commands"], ffn["total"], ffn["min"], ffn["max"]):
        raise ValueError("FFN cycles")
    if len(all_cycles) != 3801 or tokens != score["delivered_token_ids"] or summary != [(3801,30,score["whole_request_cycles"][label])]:
        raise ValueError("retirements, tokens, watchers or whole request")
print("PASS both clean exits and seven-position event traces")
