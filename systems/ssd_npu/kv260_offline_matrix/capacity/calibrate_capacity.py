"""Extract observed head rates and routed capacity at a pinned ledger revision."""
import csv
import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEDGER = "0f767178ce59327ea6affdf01614d11ad1678bc1"
EVIDENCE = "systems/ssd_npu/kv260_max_campaign/evidence"
DIGESTS = {}


def source(path):
    ref = f"{LEDGER}:{EVIDENCE}/{path}"
    raw = subprocess.check_output(["git", "show", ref], cwd=ROOT)
    DIGESTS[ref] = hashlib.sha256(raw).hexdigest()
    return raw.decode()


def utilization(report, row):
    match = re.search(r"^\| " + row + r"\s*\|\s*(\d+)\s*\|\s*\d+\s*\|\s*\d+\s*\|\s*(\d+)", report, re.M)
    assert match is not None, row
    return tuple(map(int, match.groups()))


def summarize(candidate):
    device = json.loads(source(f"{candidate}-model/device-result.json"))
    timing = source(f"{candidate}/timing.rpt")
    util = source(f"{candidate}/utilization.rpt")
    rtl = source(f"{candidate}/source-commit").strip()
    mhz = device["fabric_clock_derived_hz"]/1e6
    wire = mhz*32/1000
    gbps = device["device_counter_GB_s"]
    gmac = device["device_counter_GMAC_s"]
    summary = dict(candidate=candidate, source_commit=rtl, HP=2, fabric_MHz=mhz,
                   head_GB_s=gbps, wire_GB_s=wire, head_efficiency=gbps/wire,
                   measured_head_GMAC_s=gmac, head_MAC_per_cycle=gmac*1000/mhz)
    for mode in ("Setup", "Hold"):
        pattern = mode + r"\s*:\s+0\s+Failing Endpoints,\s+Worst Slack\s+([.\d]+)ns"
        summary[mode.lower()+"_slack_ns"] = float(re.search(pattern, timing).group(1))
    for key, row in (("LUT","CLB LUTs"), ("FF","CLB Registers"), ("BRAM","Block RAM Tile"),
                     ("URAM","URAM"), ("DSP","DSPs")):
        summary[key+"_used"], summary[key+"_total"] = utilization(util, row)
    assert abs(1 - gmac/(gbps*32/34)) < 1e-5
    return summary


if __name__ == "__main__":
    rows = [summarize(name) for name in ("khh1-img-01", "khh1-img-02-213m")]
    with (ROOT / "head-calibration.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (ROOT / "head-sources.json").write_text(json.dumps(DIGESTS, indent=2) + "\n")
    print("PASS two archived implemented heads, implied MAC/byte within 10 ppm")
