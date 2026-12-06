"""Write summary.json from the recorded runs. No new measurement."""
import hashlib
import json
from pathlib import Path

H = Path(__file__).resolve().parent
rep = json.loads((H / "replay-results.json").read_text())
mapped = json.loads((H / "mapped.json").read_text())
def row(r):
    return {k: r[k] for k in ("fixture", "engines", "stall", "rows", "mac", "accepted_bytes", "outputs",
                              "cycles_original", "cycles_fix1", "cycle_delta")}
summary = {
    "id": "FFN-FIX1-20261207", "revision": 1,
    "top": "projections_parallel", "lanes": 4, "reset": "synchronous active-low resetn",
    "vivado_run": False, "board_run": False, "timing_verified": False,
    "previous_ooc_reference": {"run": "khh2-ooc-proj4-registered-01",
        "125MHz": {"setup_ns": 0.392, "hold_ns": -0.083}, "200MHz": {"setup_ns": -2.608, "hold_ns": -0.083},
        "setup_path": "count_reg[3] -> bytes_reg[212]/D, 7.533 ns, 6 LUT levels, 84% routing",
        "hold_path": "bytes_reg[41] -> act_values RAM data input"},
    "rtl_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((H / "rtl").glob("*.v"))},
    "unchanged_files": ["kv_q8_block.v", "projections_parallel.v"],
    "replay": {"checked": rep["checked"],
               "single_engine": [row(r) for r in rep["single_engine"]],
               "parallel": [row(r) for r in rep["parallel"]]},
    "multi_command_check": {"commands": 40, "beats": 8531, "rows": 160, "modes": 4, "result": "PASS",
                            "original_rtl_same_test": "FAIL: accepts one beat past the end of a command (87 instead of 86 for rows=1)"},
    "protocol_formal": {"bounded_12_cycles": "SUCCESS", "temporal_induction": "SUCCESS at length 2",
                        "scope": "reset, launch, beat and row counters, busy encoding, done pulse; not arithmetic"},
    "yosys_xcup_mapping": [{k: v for k, v in m.items() if k != "cells"} for m in mapped],
}
(H / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
print("wrote summary.json")
