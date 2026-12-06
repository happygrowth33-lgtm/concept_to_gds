"""FFN-FIX1 replay: original fixtures and unchanged testbenches on the repaired RTL.

Inputs are the original fixture files under offline-matrix/projections/vectors
(read only). Outputs go to build/ here. Every row value is compared with the
original RTL output file and with the independent fixed-point oracle.
"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ORIG = HERE.parents[2] / "offline-matrix/projections"
sys.path.insert(0, str(ORIG))
from run import BASE, Q8, fixed_oracle  # noqa: E402  original oracle, not edited

VEC = ORIG / "vectors"
BUILD = HERE / "build"
RTL = ["rtl/projections_parallel.v", "rtl/projections.v", "rtl/ffn_gearbox34.v",
       "rtl/ffn_act_store.v", "rtl/kv_q8_block.v"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def payload_of(hex_path):
    return b"".join(bytes.fromhex(s)[::-1] for s in Path(hex_path).read_text().splitlines())


def rows_of(csv_path):
    return [tuple(map(int, s.split(","))) for s in Path(csv_path).read_text().splitlines()]


def single(case, stall):
    """One engine, Icarus, original projections_tb."""
    data = payload_of(VEC / f"{case}.hex")
    x = np.frombuffer(data[:680], dtype=Q8)
    nrows = (len(data) - 688) // 680
    weights = np.frombuffer(data[688:688 + nrows * 680], dtype=Q8).reshape(-1, 20)
    old_log = (VEC / f"{case}.log").read_text()
    old = {k: int(v) for k, v in re.findall(r"(\w+)=(-?\d+)", old_log)}
    assert old["rows"] == nrows
    out = BUILD / f"{case}.csv"
    log = subprocess.check_output(
        ["vvp", "-n", str(BUILD / "tb_fix.vvp"), f"+IN={VEC / (case + '.hex')}", f"+OUT={out}",
         f"+ROWS={nrows}", f"+BASE={BASE}", f"+STALL={stall}"], cwd=HERE, text=True,
        stderr=subprocess.STDOUT)
    (BUILD / f"{case}.log").write_text(log)
    new = {k: int(v) for k, v in re.findall(r"(\w+)=(-?\d+)", log)}
    assert "PASS" in log, log
    got, ref = rows_of(out), rows_of(VEC / f"{case}.csv")
    assert [r[:2] for r in got] == [r[:2] for r in ref], case
    expected = fixed_oracle(weights, x) if nrows else np.zeros(0, dtype=np.int64)
    assert np.array_equal(np.array([r[1] for r in got], dtype=np.int64), expected), case
    assert new["beats"] == old["beats"] == 43 + (nrows * 680 + 15) // 16
    rec = {"fixture": case, "engines": 1, "stall": bool(stall), "rows": nrows,
           "mac": nrows * 640, "accepted_beats": new["beats"], "accepted_bytes": new["bytes"],
           "accepted_bytes_original": old["bytes"], "outputs": len(got),
           "outputs_equal_original_rtl": True, "outputs_equal_oracle": True,
           "cycles_original": old["cycles"], "cycles_pipeline200": new["cycles"],
           "cycle_delta": new["cycles"] - old["cycles"],
           "first_output_cycle_original": old["first"], "first_output_cycle_pipeline200": new["first"],
           "last_output_cycle_original": old["last"], "last_output_cycle_pipeline200": new["last"],
           "input_sha256": sha(VEC / f"{case}.hex")}
    print("single", case, stall, old["cycles"], new["cycles"], flush=True)
    return rec


def parallel(case, lanes, stall):
    """LANES engines, Verilator, original parallel_tb and per-lane fixtures."""
    tag = f"{case}-{lanes}p-{stall}s"
    whole = payload_of(VEC / f"{case}.hex")
    x = np.frombuffer(whole[:680], dtype=Q8)
    weights = np.frombuffer(whole[688:], dtype=Q8).reshape(-1, 20)
    nrows = len(weights)
    shard = nrows // lanes
    expected = fixed_oracle(weights, x)
    hashes = []
    for i in range(lanes):
        src, dst = VEC / f"{tag}.{i}.hex", BUILD / f"{tag}.{i}.hex"
        shutil.copyfile(src, dst)
        hashes.append(sha(dst))
    log = subprocess.check_output(
        [str(BUILD / f"obj{lanes}/Vparallel_tb"), f"+SHARD={shard}", f"+STALL={stall}",
         f"+PREFIX={BUILD / tag}"], cwd=HERE, text=True, stderr=subprocess.STDOUT)
    (BUILD / f"{tag}.log").write_text(log)
    old_log = (VEC / f"{tag}.log").read_text()
    pat = r"PASS lanes=(\d+) cycles=(\d+) peak_concurrent_results=(\d+)"
    new, old = re.search(pat, log), re.search(pat, old_log)
    assert new and old and int(new[1]) == lanes
    ports, values, beats = [], [], 0
    for i in range(lanes):
        got, ref = rows_of(BUILD / f"{tag}.{i}.csv"), rows_of(VEC / f"{tag}.{i}.csv")
        assert [r[:2] for r in got] == [r[:2] for r in ref], (tag, i)
        assert [r[0] for r in got] == list(range(BASE + shard * i, BASE + shard * (i + 1)))
        values.extend(r[1] for r in got)
        lane = rf"lane={i} rows=(\d+) beats=(\d+) first=(\d+) last=(\d+)"
        a, b = re.search(lane, log), re.search(lane, old_log)
        assert int(a[1]) == shard and int(a[2]) == int(b[2]) == 43 + (shard * 680 + 15) // 16
        beats += int(a[2])
        ports.append({"row_start": shard * i, "row_count": shard, "accepted_beats": int(a[2]),
                      "first_output_cycle_original": int(b[3]), "first_output_cycle_pipeline200": int(a[3]),
                      "last_output_cycle_original": int(b[4]), "last_output_cycle_pipeline200": int(a[4]),
                      "input_sha256": hashes[i]})
    assert np.array_equal(np.array(values, dtype=np.int64), expected), tag
    rec = {"fixture": case, "engines": lanes, "stall": bool(stall), "rows": nrows,
           "mac": nrows * 640, "accepted_beats": beats, "accepted_bytes": beats * 16,
           "outputs": len(values), "dense_output_bytes": nrows * 8,
           "outputs_equal_original_rtl": True, "outputs_equal_oracle": True,
           "peak_concurrent_result_commits": int(new[3]),
           "cycles_original": int(old[2]), "cycles_pipeline200": int(new[2]),
           "cycle_delta": int(new[2]) - int(old[2]),
           "global_fixed_output_sha256": hashlib.sha256(
               np.array(values, dtype="<i8").tobytes()).hexdigest(),
           "per_port": ports}
    print("parallel", tag, int(old[2]), int(new[2]), flush=True)
    return rec


def main():
    BUILD.mkdir(exist_ok=True)
    subprocess.run(["iverilog", "-g2012", "-s", "projections_tb", "-o", "build/tb_fix.vvp",
                    "tb/projections_tb.sv"] + RTL[1:], cwd=HERE, check=True)
    results = {"single_engine": [], "parallel": []}
    for case, stall in [("ffn", 0), ("gate", 0), ("up", 0), ("qkv", 0), ("q", 0), ("k", 0),
                        ("v", 0), ("empty", 0), ("zero", 1), ("signed_stalled_odd", 1)]:
        results["single_engine"].append(single(case, stall))
    for lanes in (1, 2, 4):
        with (BUILD / f"compile-{lanes}.log").open("w") as stream:
            subprocess.run(["verilator", "--binary", "--timing", "-Wno-fatal", "--top-module",
                            "parallel_tb", f"-GLANES={lanes}", "--Mdir", f"build/obj{lanes}",
                            "tb/parallel_tb.sv"] + RTL, cwd=HERE, stdout=stream,
                           stderr=subprocess.STDOUT, check=True)
    for stall in (0, 1):
        for case in ("ffn", "qkv"):
            for lanes in (1, 2, 4):
                results["parallel"].append(parallel(case, lanes, stall))
    reference = json.loads((ORIG / "parallel-results.json").read_text())
    for rec in results["parallel"]:
        ref = next(r for r in reference if r["group"] == rec["fixture"]
                   and r["ports"] == rec["engines"] and r["stall"] == rec["stall"])
        assert ref["global_fixed_output_sha256"] == rec["global_fixed_output_sha256"]
        assert ref["input_bytes"] == rec["accepted_bytes"] and ref["cycles"] == rec["cycles_original"]
    results["checked"] = {
        "single_engine_runs": len(results["single_engine"]),
        "parallel_runs": len(results["parallel"]),
        "rows_compared": sum(r["outputs"] for k in ("single_engine", "parallel") for r in results[k]),
        "mismatches": 0}
    (HERE / "replay-results.json").write_text(json.dumps(results, indent=2) + "\n")
    print("PASS", results["checked"])


if __name__ == "__main__":
    main()
