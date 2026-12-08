#!/usr/bin/env python3
"""Audit local raw logs and witnesses; publish only compact numeric receipts."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from absolute_sweep import CLOCKS, PORT_FIELDS, digest

BODY_GOLD="18e625ccb3bd4eb5fd8f7fef8aae921b725e5cc188287fabe28e2f8ae194adde"

def collect(build,scheduled,output):
    output.mkdir()
    vals=[];groups={};rows=[];hashes=set();binary_hashes={}
    for p in sorted(build.glob("*.json")):
        v=json.loads(p.read_text())
        if "ops" not in v:continue
        clock=v["clock"];period=v["period_ps"];rate=v["rate_GBps"];n=v["rows"]
        assert CLOCKS[clock][0]==period
        hashes.add(v["head_sha256"])
        tag=f"{clock}-{n}"
        if tag in binary_hashes:assert binary_hashes[tag]==v["binary_sha256"]
        binary_hashes[tag]=v["binary_sha256"]
        witness=p.with_suffix(".bin")
        assert digest(witness)==v["witness_sha256"]
        groups.setdefault((n,v["scope"]),set()).add(v["witness_sha256"])
        if v["scope"]=="matrix":
            raw=witness.read_bytes()
            start=raw.index(b"op16-blk.0.attn_q.weight,0,6,")
            assert hashlib.sha256(raw[start:]).hexdigest()==BODY_GOLD
        for op,t in v["ops"].items():
            ports=t["ports"];dur=t["elapsed_ps"]
            assert len(ports)==4 and dur==t["system_cycles"]*8000
            assert abs(dur-t["head_cycles"]*period)<period
            totals={key:sum(pp[key] for pp in ports) for key in ("ar","r","aw","w","b","r_budget","w_budget","r_latency","b_latency","r_backpressure","w_backpressure")}
            assert totals["aw"]==totals["b"] and all(x["max_read_bursts"]<=12 for x in ports)
            physical=16*(totals["r"]+totals["w"])
            if rate:
                # Bounded initial credit, including any unspent fractional beat.
                assert physical*1000<=dur*rate+max(16000,rate*period)+15999
            out_bytes=4 if op.startswith("lm") else 4096 if op.startswith("op16") else 2560
            wanted=688+(n*680 if op.startswith("lm") else 696320 if op.startswith("op16") else 3*1392640)
            assert totals["r"]*16==wanted
            for pp in ports:
                if pp["r"]:assert pp["first_r_min_ps"]>=192000
                if pp["b"]:assert pp["b_min_ps"]>=96000
                rows.append([n,clock,rate,op,pp["p"],*[pp[key] for key in PORT_FIELDS]])
            vals.append({"rows":n,"clock":clock,"rate_GBps":rate,"op":op,"elapsed_ns":dur//1000,"elapsed_ps":dur,
                         "system_cycles":t["system_cycles"],"head_cycles":t["head_cycles"],"accepted_read_bytes":wanted,
                         "accepted_strobed_write_bytes":out_bytes,"serviced_16byte_beats":totals["r"]+totals["w"],
                         "aggregate_physical_GBps":round(1000*physical/dur,6),**totals})
    assert len(hashes)==1 and all(len(v)==1 for v in groups.values())
    expected={(4096,c,r,op) for c in CLOCKS for r in (0,6,9,12) for op in ("lm4096","op16-blk.0.attn_q.weight","L10-decode-0")}
    expected.update((262144,c,r,"lm262144") for c in CLOCKS for r in (6,12))
    assert {(v["rows"],v["clock"],v["rate_GBps"],v["op"]) for v in vals}==expected
    scheduled_runs=json.loads((scheduled/"results.json").read_text())
    assert len(scheduled_runs)==6 and all(v["retired"]==4 and v["stale"]==0 and v["token"]==3549 for v in scheduled_runs)
    manifest={"base":"f66fbab2b4fba518ff09f78f6bae5e39cce58485","latencies_ps":{"AR_first_R":192000,"later_of_AW_or_last_W_to_B":96000},
              "bandwidth_scope":"single aggregate, decimal GB/s, 16 bytes per newly presented R beat or accepted W beat; 0 means unlimited",
              "op14_activation":"one positive unit in element zero, all others zero; lower-index argmax",
              "argmax":{"4096":3549,"262144":67689},"head_sha256":next(iter(hashes)),
              "canonical_r36_paired_body_witness_sha256":BODY_GOLD,"executable_sha256":binary_hashes,
              "native_inputs":json.loads((Path(__file__).parent/"fixture-sha256.json").read_text()),
              "calibration":{"historical_khh2":{"calls":96,"bytes":17113024512,"cycles":285321706,"hz":199999998,"active_GBps":11.995599339974335},
                             "current_khh2_libc18":{"calls":96,"active_GBps":12.22745,"archive":"01debfd9"}},
              "qualification":"bounded RTL, synthetic aggregate DDR service, native matrices, no board or full decoder rates",
              "matrix_witness_sha256":{f"{k[0]}-{k[1]}":next(iter(h)) for k,h in groups.items()},
              "profiles":sorted(vals,key=lambda v:(v["rows"],v["op"],v["rate_GBps"],CLOCKS[v["clock"]][0]),reverse=False),
              "coupled_scheduler":scheduled_runs}
    (output/"results.json").write_text(json.dumps(manifest,indent=2)+"\n")
    with (output/"ports.csv").open("w",newline="") as f:
        w=csv.writer(f,lineterminator="\n");w.writerow(["rows","clock","aggregate_GBps","op","port",*PORT_FIELDS]);w.writerows(rows)
    index={(v["op"],v["clock"],v["rate_GBps"]):v for v in vals}
    def durations(op,rate,divisor):
        return [index[op,c,rate]["elapsed_ps"]/divisor for c in CLOCKS]
    def relative(values):return 100*(1-values[-1]/values[0])
    header=["# Absolute-time head replay", "",
            "One aggregate budget serves all four HP ports. The full-vocabulary request reads 178,258,608 bytes in 696,323 bursts and writes token 67,689 with four byte enables. All six final full scans matched the ordered per-port address/result witness.", "",
            "| Full op14 shared bandwidth | 125 MHz | 166.667 MHz | 200 MHz | 125 to 200 elapsed reduction |",
            "|---|---:|---:|---:|---:|"]
    for rate in (6,12):
        row=durations("lm262144",rate,1e9)
        header.append(f"| {rate} GB/s | "+" | ".join(f"{n:.6f} ms" for n in row)+f" | {relative(row):.4f}% |")
    header += ["","| Bounded command | Shared bandwidth | 125 MHz | 166.667 MHz | 200 MHz | 125 to 200 elapsed reduction |",
               "|---|---:|---:|---:|---:|---:|"]
    for op,label in (("lm4096","op14, 4,096 rows"),("op16-blk.0.attn_q.weight","op16, 640 × 1,024"),("L10-decode-0","op17, gate/up/down")):
        for rate in (6,9,12,0):
            v=durations(op,rate,1e6);bin_label=f"{rate} GB/s" if rate else "Unlimited"
            header.append(f"| {label} | {bin_label} | "+" | ".join(f"{n:.3f} µs" for n in v)+f" | {relative(v):.3f}% |")
    header+=["","The 4,096-row op14 is sufficient to expose the 9 GB/s crossover. At 6 GB/s the full scan spends essentially all the additional 200 MHz clock edges waiting for the shared data budget. The projected and fused-FFN cases preserve a compute and writeback component. Numerical and command timing depend on the model in the [experiment contract](../absolute-spec.md).",
             "","Each 125 and 166.667 MHz run observed minimum first-R/B distances of 192/96 ns. At 200 MHz they rounded up to 195/100 ns. The archived [per-port measurements](ports.csv) distinguish bandwidth deferral, latency waits, and VALID/READY backpressure. Their counts can overlap across ports.",
             "","The [machine-readable results](results.json) include command elapsed nanoseconds and picoseconds, both clock counts and physical traffic for every profile. Six short real-scheduler runs used the sequence cache-begin, op16, op17, op14. All ended with four retirements, zero stale completions and the 4,096-row token 3,549.",
             "","These results rank the fixture under assumed DDR service. Measuring board token rate and the mixed full decoder workload requires separate evidence."]
    (output/"README.md").write_text("\n".join(header)+"\n")
    print(f"PASS {len(vals)} command results, {len(rows)} port rows, {len(scheduled_runs)} real scheduler profiles")

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("build","scheduled","output"):ap.add_argument(name,type=Path)
    a=ap.parse_args();collect(a.build,a.scheduled,a.output)
