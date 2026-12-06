"""Run the Verilator harness on every captured head call and compare with replay.py.

    python3 check_replay.py REPLAY_BINARY MODEL.gguf REPLAY_DIR
"""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

binary, model, directory = sys.argv[1], sys.argv[2], Path(sys.argv[3])
expected = json.loads((directory / "expected.json").read_text())
offset = expected["summary"]["tensor_offset"]
jobs = []
for number, call in enumerate(expected["calls"]):
    for tile in call["tiles"]:
        # Every fourth call is also streamed with pseudo-random source stalls.
        for seed in ([0, 1 + number] if number % 4 == 0 else [0]):
            jobs.append((call, tile, seed))


def run(job):
    call, tile, seed = job
    out = subprocess.run([binary, model, str(offset), str(directory / (call["label"] + ".act")),
                          str(tile["first_row"]), str(tile["rows"]), str(seed)],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)


with ThreadPoolExecutor(8) as pool:
    results = list(pool.map(run, jobs))
cycles = []
stalled_runs = 0
for (call, tile, seed), got in zip(jobs, results):
    want_top = [[v, i] for v, i in tile["top"]]
    for key in ("rows_done", "beats_in", "flags", "checksum"):
        if got[key] != tile[key]:
            sys.exit(f"FAIL: {call['label']} rows from {tile['first_row']} seed {seed}: {key} {got[key]} != {tile[key]}")
    if got["top_valid"] != 15 or got["top"] != want_top:
        sys.exit(f"FAIL: {call['label']} rows from {tile['first_row']} seed {seed}: top {got['top']} != {want_top}")
    if seed:
        stalled_runs += 1
        assert got["stalled_cycles"] > 0
    else:
        cycles.append(got["cycles"])
        assert got["cycles"] - got["beats_in"] <= 16, got
rows = sum(tile["rows"] for call in expected["calls"] for tile in call["tiles"])
print(f"PASS: RTL matched the integer reference on {len(expected['calls'])} head calls, "
      f"{rows} real weight rows, {len(jobs)} tile runs ({stalled_runs} with source stalls); "
      f"{max(cycles)} cycles per {expected['calls'][0]['tiles'][0]['rows']}-row tile")
