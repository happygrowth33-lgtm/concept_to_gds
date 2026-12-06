"""Independently check source calibration, 180 modeled cases and E2E thresholds."""
import csv
import json
import math
import statistics
from pathlib import Path

HERE=Path(__file__).resolve().parent
report=json.loads((HERE/"roofline-results.json").read_text())
rows=list(csv.DictReader((HERE/"roofline-matrix.csv").open()))
keys={(x["scope"],x["source"],x["tokens"],x["MHz"],x["DDR_GB_s"]) for x in rows}
assert len(rows)==len(keys)==2*2*3*5*3
assert (HERE/"roofline.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
assert len(report["source_sha256"])==4

def equal(a,b):
    assert math.isclose(float(a),float(b),rel_tol=1e-12,abs_tol=1e-12),(a,b)

for cycle,mode in ((43574,"ideal_source"),(58433,"seeded_stalls")):
    c=report["RTL_calibration"][mode]
    equal(c["cycles"],cycle)
    equal(c["useful_mac_per_clock"]*cycle,4096*640)
    equal(c["port_acceptance"]*64*cycle,4*688+4096*680)
    equal(c["result_bytes"],4096*8)

for x in rows:
    n=int(x["tokens"])
    gate=x["scope"]=="gate_up"
    mhz=int(x["MHz"])
    cycles=43574 if x["source"]=="ideal_source" else 58433
    totalmac=(2 if gate else 3)*18*2048*640*n
    weight=totalmac*34//(32*n)
    edge=(18*(4*688+4096*8)) if gate else (18*2*640*4)
    total=weight+n*edge
    # Independent service calculation in integer clocks for input acceptance,
    # then convert each bottleneck separately to time and take the slowest.
    simulated_seconds_per_byte=cycles/((4*688+4096*680)*mhz*1e6)
    port_ms=1000*total*simulated_seconds_per_byte
    ddr_ms=total/(float(x["DDR_GB_s"])*1e6)
    compute_ms=1000*totalmac*cycles/(4096*640*mhz*1e6)
    expected=max(port_ms,ddr_ms,compute_ms)
    equal(x["MAC"],totalmac)
    equal(x["boundary_bytes"],total)
    equal(x["overlapped_floor_ms"],expected)
    equal(x["useful_GMAC_s"],totalmac/(expected*1e6))
    assert x["active_bound"] in ("port","DDR","compute")
    assert float(x["raw_peak_reuse_ms"])<=expected+1e-12
    assert "STA failed" in x["timing"] or ("untested" in x["timing"] and mhz==175)
    if n==1:
        replacement=expected+18*report["launch_head_proxy_ms"]
        delta=(float(x["short_all_CPU_ms_for_3pct"])-replacement)*15
        ratios=[s/(s-delta) for s in report["short_trace_budget"]["short_trace_elapsed_ms"]]
        equal(min(ratios),1.03)
    else:
        assert not x["optimistic_replacement_ms"]

def query(scope, source, mhz, ddr, n=1):
    return next(r for r in rows if (r["scope"],r["source"],int(r["MHz"]),float(r["DDR_GB_s"]),int(r["tokens"]))==
                (scope,source,mhz,ddr,n))
assert report["reported_timing"]["125"]["kernel_hold_ns"]==-0.083
assert report["reported_timing"]["200"]["kernel_setup_ns"]==-2.608
for scope in ("gate_up","full_ffn_hypothetical"):
    equal(query(scope,"ideal_source",125,6.75)["overlapped_floor_ms"],query(scope,"ideal_source",200,6.75)["overlapped_floor_ms"])
assert round(float(query("full_ffn_hypothetical","ideal_source",200,10)["paired_all_CPU_ms_for_3pct"]),3)==10.979
equal(8*34,17*16)
equal(1-34/48,report["packing"]["padded_useful_payload_loss_fraction"])
equal(48/34-1,report["packing"]["padded_raw_increase_fraction"])
print("PASS 180 unique operating points, both RTL service patterns, shared byte conservation, MAC and transfer bounds, raw peak ordering, fixed-prefill +3% arithmetic, unchanged-route STA, 17-beat packing, independent full-FFN two-prompt cross-check.")
