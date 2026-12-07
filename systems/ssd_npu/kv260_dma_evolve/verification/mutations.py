#!/usr/bin/env python3
"""Run three precise externally observable faults against the frozen RTL gate."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

MUTATIONS = (
    ("swap_packed_q40_words", "pfl_result_dma.v", ": {rd_data,low_word};",
     ": {low_word,rd_data};", "Q40 mismatch"),
    ("ignore_final_b_error", "pfl_result_dma.v", "error <= m_axi_bresp != 2'b00;",
     "error <= 1'b0;", "bad terminal status=00000002"),
    ("early_done_before_b", "kv260_live_prefill.v", "WRITEBACK: if (wb_done) begin",
     "WRITEBACK: if (wb_done || wb_bytes == out_length) begin", "read 00008 wanted 00000001, got 00000002"),
)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("rtl", type=Path)
    p.add_argument("vectors", type=Path)
    p.add_argument("new_run", type=Path)
    args = p.parse_args()
    args.new_run.mkdir()
    script = Path(__file__).with_name("run_rtl.py")
    report = []
    for name, filename, old, new, signature in MUTATIONS:
        area = args.new_run / name
        modified = area / "rtl"
        shutil.copytree(args.rtl, modified)
        original = modified / filename
        code = original.read_text()
        if code.count(old) != 1:
            raise ValueError(f"Mutation anchor changed for {name}")
        original.write_text(code.replace(old, new))
        result = subprocess.run([sys.executable, str(script), str(modified), str(args.vectors),
                                 str(area/"run"), "--case", "holdout_tail_b3_odd", "--seed", "51269"],
                                capture_output=True, text=True, timeout=50)
        log = area / "run/holdout_tail_b3_odd/seed-51269.log"
        if result.returncode == 0 or not log.exists() or signature not in log.read_text():
            raise ValueError(f"{name} escaped the test or failed before its witness: {result.stderr}")
        report.append({"mutation": name, "source": filename,
                       "original_sha256": hashlib.sha256(code.encode()).hexdigest(),
                       "mutated_sha256": hashlib.sha256(original.read_bytes()).hexdigest(),
                       "observed_error": next(line for line in log.read_text().splitlines() if signature in line)})
    print(json.dumps({"scope": "Test sensitivity; separate mutated candidate copies", "detected": report}, indent=2))


if __name__ == "__main__":
    main()
