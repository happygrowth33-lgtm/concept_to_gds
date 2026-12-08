"""Reconcile selected short16 issue-to-retire service with MMIO call wall clocks."""
import argparse
import csv
import gzip
import hashlib
import io
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path

TRACE_SHA = "f81a043915ea7710825f0713e4d53942e5ef1e9e78c12d20080a7148d877040e"
TIMING_SHA = "6a730563f94dd5ab17925e8e4ecc7302e5b8cb84a7093d2fa11afa6e2436c32f"
HEAD = (14, 16, 17)
FIELDS = ("commands", "service_cycles", "physical_read_bytes", "physical_write_bytes", "ar", "b")
MHZ = {"125": Fraction(125), "166.667": Fraction(500, 3), "200": Fraction(200)}


def require(value, message):
    if not value:
        raise ValueError(message)


def pinned(data, sha):
    require(hashlib.sha256(data).hexdigest() == sha, "input fingerprint mismatch")
    return data.decode()


def intervals(trace, timing):
    by_pos = [{} for _ in range(21)]
    startup = None
    summary = None
    submit = []
    emitted = []
    recorded = []
    pcs = [[] for _ in by_pos]
    for row in csv.reader(io.StringIO(trace)):
        if row[0] == "submit":
            submit.append(tuple(map(int, row[1:])))
        elif row[0] == "token":
            emitted.append(tuple(map(int, row[1:])))
        elif row[0] == "ddr_token":
            recorded.append(tuple(map(int, row[1:])))
        elif row[0] == "summary":
            require(summary is None, "duplicate summary")
            summary = tuple(map(int, row[1:]))
        elif row[0] == "retire":
            pos, pc, op, _, _, reads, writes, ar, b, ticks = map(int, row[1:])
            if not submit:
                require(startup is None and (pos, pc, op, ticks) == (0, 0, 1, 3), "startup BEGIN")
                startup = ticks
                continue
            require(pos == submit[-1][0] and ticks > 0, "retirement outside its submitted call")
            pcs[pos].append(pc)
            agg = by_pos[pos].setdefault(op, Counter())
            agg.update(dict(zip(FIELDS, (1, ticks, reads, writes, ar, b), strict=True)))
    rows = [{k: int(v) for k, v in r.items()} for r in csv.DictReader(io.StringIO(timing))]
    require(len(rows) == len(submit) == 21 and len(emitted) == len(recorded) == 16, "token history")
    require(startup == 3 and summary == (11431, 46, 133033668), "retirement/total cycle summary")
    for i, r in enumerate(rows):
        require((i,r['input_id'],int(i >= 5)) == submit[i] and r["position"] == i and r["gather"] == (i >= 5),
                "MMIO and submit mismatch")
        require(i == 0 or rows[i-1]["end_cycle"] == r["start_cycle"], "position continuity")
        require(pcs[i] == list(range(1, 546 if i >= 5 else 543)), "command coverage")
        if i >= 5:
            require(emitted[i-5] == (i-5, r['mmio_result']) and recorded[i-5] == (i,r['mmio_result']), "MMIO output")
        if i > 5:
            require(r['input_id'] == rows[i-1]['mmio_result'], "feedback edge")
    require(rows[0]["start_cycle"] == 1072 and rows[-1]["end_cycle"] == summary[-1], "wall interval")
    return by_pos, rows


def clocks(wall, head, delivered):
    estimates = {}
    for label, mhz in MHZ.items():
        system_cycles = wall - head + head * 125 / mhz
        seconds = system_cycles / 125_000_000
        estimates[label] = {"elapsed_ms":round(float(seconds*1000),6),
                            "speedup":round(float(wall/system_cycles),8),
                            "output_tokens_per_s":round(float(delivered/seconds),6)}
    return estimates


def group(indices, by_pos, rows, delivered):
    op_totals = {}
    wall = 0
    for i in indices:
        wall += rows[i]["end_cycle"] - rows[i]["start_cycle"]
        for op, counts in by_pos[i].items():
            op_totals.setdefault(op, Counter()).update(counts)
    service = sum(v["service_cycles"] for v in op_totals.values())
    head = sum(op_totals.get(k,{}).get("service_cycles",0) for k in HEAD)
    require(service <= wall and head <= service, "unreconciled service")
    return {"wall":wall, "service":service, "outside_service":wall-service,
            "head_service":head, "head_fraction_service":round(head/service,9),
            "head_fraction_wall":round(head/wall,9), "ops":op_totals,
            "clock_sensitivity":clocks(wall,head,delivered)}


def analyze(directory):
    raw = directory/"full.csv"
    trace = raw.read_bytes() if raw.exists() else gzip.decompress((directory/"full.csv.gz").read_bytes())
    by_pos, rows = intervals(pinned(trace,TRACE_SHA), pinned((directory/"position-timing.csv").read_bytes(),TIMING_SHA))
    phases = {key: group(indices, by_pos, rows, delivered) for key,indices,delivered in (
        ("prompt_to_first",range(6),1), ("post_first_decode",range(6,21),15), ("prompt_to_final",range(21),16))}
    positions = []
    for i in range(21):
        g = group([i],by_pos,rows,1)
        positions.append({"position":i, "wall":g["wall"], "service":g["service"],
                          "outside":g["outside_service"], "op14":by_pos[i].get(14,{}).get("service_cycles",0),
                          "op16":by_pos[i][16]["service_cycles"], "op17":by_pos[i][17]["service_cycles"]})
    total = phases["prompt_to_final"]
    require(total["wall"] + 1072 == 133033668 and sum(c["commands"] for c in total["ops"].values()) + 1 == 11431,
            "whole request reconciliation")
    prefix = group([6], by_pos, rows, 1)
    cloned = phases["prompt_to_first"]["wall"] + 15*prefix["wall"]
    decode = phases["post_first_decode"]
    growth = {op: counts["service_cycles"] - 15*prefix["ops"][op]["service_cycles"]
              for op, counts in decode["ops"].items()}
    head_cmd = by_pos[5][14]
    require(all(by_pos[i][14] == head_cmd for i in range(5,21)), "variable head command profile")
    scan_rates = {name:round(float(head_cmd["physical_read_bytes"]*mhz /
                                 (head_cmd["service_cycles"]*1000)),6) for name,mhz in MHZ.items()}
    return {"op14_target_read_decimal_GBps":scan_rates, "source":{"rtl":"692b0fa99a6774530a119c5d3be207e87f4090b2", "retire_csv_sha256":TRACE_SHA,
                      "mmio_csv_sha256":TIMING_SHA, "trace_archive_commit":"c9e44e1f978a7596c35abc9ca2a3c600aed4aaa8",
                      "simulator_total_cycles":133033668, "startup_cycles":1072, "startup_begin_service":3,
                      "startup_outside_service":1069, "read_first_min_cycles":24, "write_response_min_cycles":12},
            "phases":phases,"positions":positions,
            "same_img03_seven_position_prefix":{"position6_wall":prefix["wall"], "position6_head":prefix["head_service"],
                   "six_prompt_plus_15_copies_of_position6":cloned,
                   "actual_extra_cycles_vs_cloned":total["wall"]-cloned,
                   "extra_service_cycles_by_op":{k:v for k,v in growth.items() if v},
                   "extra_outside_service":total["wall"]-cloned-sum(growth.values())}}


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace_directory",type=Path)
    args=parser.parse_args()
    print(json.dumps(analyze(args.trace_directory),indent=2))
