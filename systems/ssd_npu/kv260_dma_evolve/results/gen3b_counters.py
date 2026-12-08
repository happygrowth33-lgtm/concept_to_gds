"""Optional replay using the private Gen3b collection and its original routed reports."""
import hashlib
import json
import re
import sys
from pathlib import Path

campaign = Path(sys.argv[1]).resolve()
trial_dir = campaign / "board/cacheable-return-dev"
readback = trial_dir / "board-receipt"
public = json.loads((Path(__file__).resolve().parents[1] / "gen23/cacheable-return/measured-results.shareable.json").read_bytes())
inventory = (readback / "READBACK.json").read_bytes()
assert hashlib.sha256(inventory).hexdigest() == public["raw_inventory_sha256"]
files = json.loads(inventory)
counters = {}
rows = 0
for name, meta in files.items():
    match = re.fullmatch(r"result-(stock|cacheable)-([123])\.[^/]+/model/\2-(short|storage)-q0-neon\.stderr", name)
    if not match:
        continue
    data = (readback / name).read_bytes()
    assert hashlib.sha256(data).hexdigest() == meta["sha256"]
    rows += 1
    counts = dict(prefill_read_B=0, prefill_write_B=0, head_read_B=0, head_calls=0, prefill_tiles=0)
    for line in data.decode().splitlines():
        fields = dict(re.findall(r"(\w+)=([\w.-]+)", line))
        if line.startswith("PFL_LAUNCH "):
            size = int(fields["bytes"])
            assert size == 16 * (int(fields["act_beats"]) + int(fields["weight_beats"]))
            counts["prefill_read_B"] += size
            counts["prefill_write_B"] += int(fields["result_bytes"])
            counts["prefill_tiles"] += 1
        if line.startswith("KHH_DMA ") and fields["phase"] in ("prefill", "decode"):
            counts["head_read_B"] += int(fields["bytes"])
            counts["head_calls"] += int(fields["calls"])
    prompt = match.group(3)
    assert counts == counters.setdefault(prompt, counts.copy())
    prompt_row = public["arms"][match.group(1)]["raw_prompt_metrics"][int(match.group(2)) - 1]["prompt"][prompt]
    assert counts["head_calls"] == 16 and counts["prefill_write_B"] == prompt_row["result_bytes"]
assert rows == 12

orig = campaign / "physical/gen1-dma-img01/out"
firmware = hashlib.sha256((orig / "image.bit.bin").read_bytes()).hexdigest()
assert firmware == public["profile"]["common_firmware_sha256"]
util = (orig / "utilization.rpt").read_bytes()
used = {}
for label in ("CLB LUTs", "CLB Registers", "Block RAM Tile", "DSPs", "URAM"):
    used[label] = int(re.search(r"^\| " + label + r" +\| +(\d+) +\|", util.decode(), re.M)[1])
print(json.dumps({"timed_requests": rows, "per_request": counters, "image_sha256": firmware,
                  "routed_cells": used, "utilization_report_sha256": hashlib.sha256(util).hexdigest()},
                 indent=2, sort_keys=True))
