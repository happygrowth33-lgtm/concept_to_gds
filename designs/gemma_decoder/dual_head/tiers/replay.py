#!/usr/bin/env python3
"""Compile and execute a bounded real scheduler using the selected physical stage's RTL files."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

TB = Path(__file__).resolve().parents[1] / "tb"
sys.path.insert(0, str(TB))
from absolute_sweep import argmax, digest

# A 166.667 MHz target is the rounded spelling of the 6000 ps simulation clock.
CLOCKS = {
    166.667: (6000, 1177, "9e46c4fe678de491e664214e3edd84938e0baf4ac5574a4ffd074a597578211a",
              "b931680ce48e60b54cf81ed74fca5dc9b55e4ef3a00cf9cb99da9fc05d3ad4ed"),
    200: (5000, 731, "127d724915c93b747d80ab5356aa043e6b237b335275ce728795ef5229d873bb",
          "27133e69b2535678e4b63fb06fcf82089e297bab1afb570e6d5ead8c57027460"),
}

def clock_profile(stage):
    meta = json.loads((stage / "source-manifest.json").read_text())
    target = meta.get("head_target_mhz")
    if meta.get("system_target_mhz") != 125 or target not in CLOCKS:
        raise ValueError("Unsupported stage clock")
    period, phase, bd, timing = CLOCKS[target]
    if digest(stage / "bd.tcl") != bd or digest(stage / "build.tcl") != timing:
        raise ValueError("Clock source disagrees with staged manifest")
    return period, phase


def replay(stage, out, proj, fixtures, head):
    os.setpriority(os.PRIO_PROCESS, 0, 20)
    out.mkdir()
    witness = out / "scheduled.bin"
    native = json.loads((TB / "fixture-sha256.json").read_text())
    if digest(proj) != native["arena_sha256"] or digest(head) != "f04e39f80b7a3c7a79a1d49782d7d271a0a625758f6d18693fa742fa6906701b":
        raise ValueError("Native weight pin mismatch")
    for name, sha in native["fixtures_sha256"].items():
        if digest(fixtures / name) != sha:
            raise ValueError(name)
    period, phase = clock_profile(stage)
    for line in (stage / "SHA256SUMS").read_text().splitlines():
        h, name = line.split(maxsplit=1)
        if digest(stage / name) != h:
            raise ValueError(name)
    top = out / "head_cut_test.sv"
    rtl = stage / "rtl"
    subprocess.run([sys.executable, TB / "make_cut.py", top, "4096", rtl / "003_gemma_decoder_kv260.sv"], check=True)
    subprocess.run([sys.executable, TB / "absolute_scheduler.py", out, fixtures, "4096"], check=True)
    for f in ("gelu_groups.hex", "gelu_shapes.hex"):
        shutil.copy2(stage / "memory" / f, out / f)
    sources = sorted(p for p in rtl.iterdir() if p.suffix in (".v", ".sv"))
    exe = out / "obj/Vhead_cut_test"
    with (out / "build.log").open("w") as log:
        subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "1", "-O2",
                        "-CFLAGS", "-std=c++17 -O2 -DABS_SCHEDULED", "-Wno-fatal",
                        "--top-module", "head_cut_test", "--Mdir", exe.parent,
                        "+define+GQA_FOLDED_EXP", "+define+GQA_OUTPUT_LOOKAHEAD", "+define+GEMMA_DUAL_HEAD",
                        "-I" + str(out), "-I" + str(stage / "include"), top, *sources, TB / "test.cpp"],
                       cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True)
    token = argmax(head, 4096)
    if token != 3549:
        raise ValueError("Native argmax")
    with (out / "replay.log").open("w") as log:
        subprocess.run([exe, proj, fixtures, str(period), str(phase), witness, "12", head, "4096", str(token), "matrix"],
                       cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True)
    lines = (out / "replay.log").read_text().splitlines()
    events = [list(map(int, line.split(",")[1:])) for line in lines if line.startswith("SCHED,")]
    if lines[-1] != "PASS" or [(a,b,d,e) for a,b,c,d,e in events] != [(16,1,43563,4096),(17,2,261163,2560),(14,3,174123,4)]:
        raise ValueError("Scheduled retirement sequence or counts " + repr(events))
    result = {"period_ps": period, "phase_ps": phase, "aggregate_GBps": 12, "read_write_latency_ps": [192000,96000],
              "scheduled_events_op_pc_elapsed_ps_rbeats_wbytes": events, "witness_sha256": digest(witness),
              "stage_sha256": digest(stage / "SHA256SUMS"), "token": token, "native_outputs": "pass"}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("stage", "out", "projections", "fixtures", "head"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    replay(*(p.resolve() for p in vars(args).values()))
