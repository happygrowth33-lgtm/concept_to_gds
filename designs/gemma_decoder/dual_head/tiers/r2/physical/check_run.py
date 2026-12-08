"""Independent inspection of the collected full-system artifact. No device operations."""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPORTS = ("source-verified.log stdout.log vivado.log generated_wrapper.v bd-port-check.log "
           "synthesized-hierarchy.rpt synthesized-utilization.rpt placed-timing.rpt route.rpt timing.rpt "
           "clock-interaction.rpt cdc.rpt bus-skew.rpt exceptions.rpt clocks.rpt utilization.rpt "
           "hierarchical-utilization.rpt drc.rpt bootgen.log payload.sha256 image.bit image.bit.bin").split()


def need(test, reason):
    if not test:
        raise ValueError(reason)


def digest(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def closed(log):
    markers = ["THREADS general.maxThreads 1", "THREADS synth.maxThreads 1",
               "PS_ONLY 171 generated BD port declarations verified",
               "HEAD_BD post-validation CSR and all four HP clock, reset and AXI connections checked",
               "HEAD_CDC constraints applied on 367 bundled data bits, 80 Gray bits, four control toggles and ten FIFO payloads",
               "HEAD_CDC routed connectivity and active exception precedence checked for 447 crossing bits and four toggles"]
    for marker in markers:
        need(log.splitlines().count(marker) == 1, "missing or repeated " + marker)
    need(re.search(r"^HEAD_RESET checked [1-9]\d* downstream decoder endpoints with six STA queries$", log, re.M),
         "missing routed reset coverage")
    paths = {}
    for scope in ("head", "decoder", "global"):
        for check in ("max", "min"):
            values = re.findall(rf"^CLOSED {scope} {check} ([+-]?[\d.]+) ns$", log, re.M)
            need(len(values) == 1 and float(values[0]) > 0, f"invalid {scope} {check} closure")
            paths[f"{scope}_{check}_ns"] = float(values[0])
    clocks = {"/csr": 125000000}
    for lane in range(4):
        clocks[f"/hp{lane}"] = clocks[f"/ps/S_AXI_HP{lane}_FPD"] = 200000000
    for name, target in clocks.items():
        hz = re.findall(rf"^CLOCK {name} ([\d.]+) Hz$", log, re.M)
        need(len(hz) == 1 and abs(float(hz[0]) - target) <= target * .001, "wrong BD clock " + name)
    for rom in ("deck.hex", "gelu_groups.hex", "gelu_shapes.hex"):
        need(any(rom in line and "readmem" in line.lower() and "success" in line.lower()
                 for line in log.splitlines() if line.startswith("INFO")), "no ROM load " + rom)
    need(not re.search(r"^ERROR:", log, re.M), "Vivado error")
    return paths


def review(run, pins):
    out = run / "out"
    origin = {"stage/SHA256SUMS": pins["stage_manifest_sha"]}
    for name in REPORTS:
        need((out / name).stat().st_size > 0, "empty output " + name)
        origin["out/" + name] = digest(out / name)
    expected = sorted(f"{sha}  {name}" for name, sha in origin.items())
    need(sorted((run / "origin.sha256").read_text().splitlines()) == expected, "origin receipt mismatch")
    need((out / "bd-port-check.log").read_text().strip() == "171 generated BD port declarations verified",
         "actual generated board port count differs")
    subprocess.run([sys.executable, "-B", HERE.parent / "check_archive.py", "tier1-200", run / "source.tar",
                    "--generated-wrapper", out / "generated_wrapper.v"], check=True)
    need((out / "payload.sha256").read_text().splitlines() ==
         [f"{origin['out/' + name]}  {name}" for name in ("image.bit", "image.bit.bin")], "payload digest mismatch")
    slacks = closed((out / "vivado.log").read_text())
    skew = (out / "bus-skew.rpt").read_text()
    need("(MET)" in skew and "(VIOLATED)" not in skew, "routed bus skew")
    route = (out / "route.rpt").read_text()
    def nets(label):
        m = re.search(label + r"\.+\s*:\s*(\d+)\s*:", route)
        need(m, "missing routed net count")
        return int(m[1])
    total = nets("of routable nets")
    need(total > 0 and total == nets("of fully routed nets") and nets("nets with routing errors") == 0,
         "incomplete route")
    timing = (out / "timing.rpt").read_text()
    need("Vivado v.2022.2" in timing and "xck26-sfvc784" in timing and
         "All user specified timing constraints are met." in timing, "wrong timing report or timing violations")
    checks = ("no_clock constant_clock pulse_width_clock unconstrained_internal_endpoints no_input_delay "
              "no_output_delay multiple_clock generated_clocks loops partial_input_delay partial_output_delay latch_loops")
    for name in checks.split():
        need(re.search(rf"^\d+\.\s+checking\s+{name} \(0\)", timing, re.M), "missing or failing check_timing " + name)
    summary = re.search(r"TPWS Total Endpoints[^\n]*\n\s*-+[^\n]*\n([^\n]+)", timing)
    need(summary, "missing timing summary")
    row = summary[1].split()
    need(len(row) == 12, "wrong timing summary")
    for i in (0, 4, 8):
        need(float(row[i]) > 0 and float(row[i+1]) == 0 and int(row[i+2]) == 0 and int(row[i+3]) > 0,
             "setup, hold or pulse-width margin failed")
    need(not re.search(r"\|\s*(Critical Warning|Error)\s*\|", (out / "drc.rpt").read_text(), re.I), "critical DRC")
    for pin, period in (("CLKOUT0", 8), ("CLKOUT1", 5)):
        matches = re.findall(r"^\S+\s+([\d.]+)\s+\{[^}]+\}\s+(\S+)\s+\{[^}]+/mmcme4_adv_inst/" + pin + r"\}",
                             (out / "clocks.rpt").read_text(), re.M)
        need(len(matches) == 1 and abs(float(matches[0][0]) - period) <= .02 and "G" in matches[0][1],
             "missing routed clock " + pin)
    cdc = (out / "cdc.rpt").read_text()
    need("Vivado v.2022.2" in cdc and "report_cdc" in cdc and "CDC" in cdc, "missing native CDC report")
    return {"timed_paths": slacks, "routed_nets": total, "origin_sha256": digest(run / "origin.sha256"),
            "stage_sha256": digest(run / "source.tar"), "image_sha256": origin["out/image.bit"],
            "cdc_report_sha256": origin["out/cdc.rpt"], "scope": "routed artifact pending independent CDC report review"}
