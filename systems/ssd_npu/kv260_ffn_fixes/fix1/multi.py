"""FFN-FIX1 extra check: back-to-back commands, source never idle, random rows 0..9."""
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "offline-matrix/projections"))
from run import Q8, fixed_oracle  # noqa: E402

B = HERE / "build"
rng = np.random.default_rng(20261207)
plan = [0, 1, 2, 3, 0, 9, 1, 8, 5, 4, 7, 6, 2, 1, 0, 3] + [int(v) for v in rng.integers(0, 10, 24)]
payload, expected = b"", []
for c, rows in enumerate(plan):
    x = np.zeros(20, dtype=Q8)
    x["lanes"] = rng.integers(-128, 128, size=(20, 32), dtype=np.int16)
    x["scale"] = rng.choice([2**-24, 2**-20, 0.01, -0.02, 0.3], size=20)
    w = np.zeros((rows, 20), dtype=Q8)
    w["lanes"] = rng.integers(-128, 128, size=(rows, 20, 32), dtype=np.int16)
    w["scale"] = rng.choice([2**-24, -2**-21, 0, 0.03, -0.17], size=(rows, 20))
    cmd = x.tobytes() + bytes(rng.integers(0, 256, 8, dtype=np.uint8)) + w.tobytes()
    cmd += bytes(rng.integers(0, 256, -len(cmd) % 16, dtype=np.uint8))   # pad bytes are arbitrary
    payload += cmd
    if rows:
        expected += [(c, 1000 * c + i, int(v)) for i, v in enumerate(fixed_oracle(w, x))]
payload += bytes(rng.integers(0, 256, 16 * 64, dtype=np.uint8))          # beats past the last command
(B / "multi.hex").write_text("".join(payload[i:i+16][::-1].hex() + "\n" for i in range(0, len(payload), 16)))
(B / "multi.plan").write_text("".join(f"{r:x}\n" for r in plan))
for name, rtl in (("fix1", ["rtl/projections.v", "rtl/ffn_gearbox34.v", "rtl/ffn_act_store.v", "rtl/kv_q8_block.v"]),):
    subprocess.run(["iverilog", "-g2012", "-s", "multi_tb", "-o", f"build/multi_{name}.vvp", "tb/multi_tb.sv"] + rtl,
                   cwd=HERE, check=True)
    for stall in (0, 1):
        for gap in (0, 3):
            out = B / f"multi-{name}-{stall}s-{gap}g.csv"
            log = subprocess.run(["vvp", "-n", f"build/multi_{name}.vvp", "+IN=build/multi.hex", "+PLAN=build/multi.plan",
                                  f"+OUT={out}", f"+NCMD={len(plan)}", f"+STALL={stall}", f"+GAP={gap}"],
                                 cwd=HERE, text=True, capture_output=True).stdout
            (B / f"multi-{name}-{stall}s-{gap}g.log").write_text(log)
            ok = re.search(r"PASS commands=(\d+) beats=(\d+)", log)
            assert ok, log[-600:]
            got = [tuple(map(int, s.split(","))) for s in out.read_text().splitlines()]
            assert got == expected, (stall, gap)
            print(f"PASS {name} stall={stall} idle_gap={gap} commands={ok[1]} beats={ok[2]} rows={len(got)}", flush=True)
