"""Summarize qualified full-model FPGA head timing using the routed image's generated clock."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics

parser = argparse.ArgumentParser()
parser.add_argument("run", type=Path, help="directory with model, clock.json and physical qualification")
a = parser.parse_args()
model = a.run / "model"
clock = json.loads((a.run / "clock.json").read_text())
manifest = json.loads((model / "manifest.json").read_text())
if manifest["kind"] not in ("KHH1", "KHH2") or manifest["bitstream_sha256"] != clock["bit_sha256"]:
    raise ValueError("clock provenance differs from the application run")
clock_readback = json.loads((a.run / "quiescence-start.json").read_text())
if clock_readback["quiescent"] != 1 or clock_readback["pl0_ref_hz"] != clock["pl0_ref_hz"]:
    raise ValueError("reference clock not confirmed")
hz = clock["pl0_ref_hz"] * clock["multiplier_numerator"] / clock["multiplier_denominator"]
rows = [json.loads(s) for s in (model / "runs.jsonl").read_text().splitlines()]
pl = [r for r in rows if r["arm"] == "pl" and r["round"]]
if len(pl) != 6 or any(not r["oracle_pass"] for r in pl):
    raise ValueError("six measured exact outputs required")
staged = []
for run in pl:
    parts = dict(f.split("=", 1) for f in run["staging"][0].split()[1:])
    staged.append(int(parts["staging_ns"]))
total = dict(calls=0, macs=0, bytes=0, cycles=0, ioctl_ns=0, driver_ns=0, certified=0, fallback=0)
ports = 4 if manifest["kind"] == "KHH2" else 2
stream_bytes = 178257920 + 688*ports
for run in pl:
    for phase, n in (("prefill", 1), ("decode", 15)):
        c = run["dma"][phase]
        if (c["calls"], c["rows"], c["macs"], c["bytes"]) != (n, n*262144, n*262144*640, n*stream_bytes):
            raise ValueError("wrong vocabulary scope")
        if (c["bytes"] > ports*16*c["cycles"] or c["cycles"]*1e9 > hz*c["driver_ns"]*1.01
                or not 0 < c["driver_ns"] <= c["ioctl_ns"]):
            raise ValueError("invalid physical counter window")
        for field in ("calls", "bytes", "macs", "cycles", "ioctl_ns", "driver_ns"):
            total[field] += c[field]
        for field in ("certified", "fallback"):
            total[field] += run["hook"][phase][field]
result = dict(timed_head_calls=total["calls"], certified=total["certified"], fallback=total["fallback"],
              fabric_clock_derived_hz=hz, mean_driver_ms_per_head=total["driver_ns"]/1e6/total["calls"],
              mean_ioctl_ms_per_head=total["ioctl_ns"]/1e6/total["calls"],
              device_counter_GB_s=total["bytes"]*hz/total["cycles"]/1e9,
              device_counter_GMAC_s=total["macs"]*hz/total["cycles"]/1e9,
              median_weight_staging_ms=statistics.median(staged)/1e6,
              trace_sha256=hashlib.sha256((model/"runs.jsonl").read_bytes()).hexdigest())
print(json.dumps(result, indent=2))
