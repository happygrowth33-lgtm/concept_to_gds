"""Check stream-out, post-route timing, and detailed-router violations."""
import json
import math
from pathlib import Path
import sys

from klayout.db import Layout


def report_number(report, key):
    value = report.get(key)
    if type(value) not in (int, float) or not math.isfinite(value):
        sys.exit(f"Missing or invalid metric: {key}")
    return value


gds_path, expected_top, log_dir, metrics_path = sys.argv[1:]
layout = Layout()
layout.read(gds_path)
tops = layout.top_cells()
if len(tops) != 1 or tops[0].name != expected_top:
    sys.exit(f"Expected one top cell named {expected_top}, found {[cell.name for cell in tops]}")

top = tops[0]
if top.bbox().empty() or not any(top.each_inst()):
    sys.exit(f"{expected_top} has no placed geometry")
print(f"PASS: {top.name}, {layout.cells()} cells, bounds {top.dbbox()} µm")

logs = Path(log_dir)
finish = json.loads((logs / "6_report.json").read_text())
route = json.loads((logs / "5_2_route.json").read_text())
setup = report_number(finish, "finish__timing__setup__ws")
hold = report_number(finish, "finish__timing__hold__ws")
area = report_number(finish, "finish__design__instance__area")
power = report_number(finish, "finish__power__total")
violations = report_number(route, "detailedroute__route__drc_errors")

print(f"Post-route setup slack {setup:g} ns, hold slack {hold:g} ns")
print(f"Instance area {area:g} µm², estimated power {power * 1e6:g} µW")
print(f"Detailed-router violations: {violations:g}")
if setup < 0 or hold < 0 or violations != 0:
    sys.exit("FAIL: post-route timing or detailed routing check")
Path(metrics_path).write_text(json.dumps({
    "setup_slack_ns": setup,
    "hold_slack_ns": hold,
    "instance_area_um2": area,
    "estimated_power_uw": power * 1e6,
    "router_violations": violations,
}, indent=2) + "\n")
