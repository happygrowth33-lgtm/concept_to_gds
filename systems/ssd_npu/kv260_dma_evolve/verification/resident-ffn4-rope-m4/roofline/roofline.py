#!/usr/bin/env python3
"""Calibrated offline roofline for the r15 full-device candidate (45165b3 RTL at 125 MHz).

Standard library only. Reads retained evidence under the campaign build root, verifies each
input by SHA-256 and writes audit.json next to this file. `--check` recomputes and compares.
No board, Vivado, model weights or prompt text are read. Every row cites its sources.

Inputs (relative to build/kv260-gemma-dma-evolve):
  K  board/khh2/device.json          physical four-HP head service at 200 MHz
  R  board/khh2/model/runs.jsonl     matched application timings, CPU-body + FPGA-head arm
  N  integ-ffn4-rope-run/sys-45165b3-normal/full.csv   seven-position full-device trace
  S  integ-ffn4-rope-run/sys-ae6d333-stalls/full.csv   same request, stalled AXI responder
  C  physical/resident-ffn4-rope-img01-stage/{bd,build}.tcl   125 MHz clock requirement
"""
import csv, hashlib, json, re, statistics, sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent.parent / 'resident-ffn4-rope'
KHH2 = HERE.parents[2] / 'roofline/four-port'
ARCHIVED_INPUTS = {
    'K': KHH2 / 'device.json',
    'R': KHH2 / 'model/runs.jsonl',
    'N': PRIOR / 'replay/full.csv',
    'S': PRIOR / 'stalled/raw/full.csv',
    'Cbd': HERE / 'bd.tcl',
    'Cbuild': HERE / 'build.tcl',
}
PINS = {
    "K": ("board/khh2/device.json", "18559a236aee6ba1c42d5887982c25e2c942112f77a00178a318c8285fbdba3d"),
    "R": ("board/khh2/model/runs.jsonl", "b96621daee4153ada7f3772c2b71bd4fc5923197504bc79f5ba9503e67294615"),
    "N": ("integ-ffn4-rope-run/sys-45165b3-normal/full.csv", "fc5057842883a687b62cc373a55b5210863904e39fee6d160f8c6738fd21c717"),
    "S": ("integ-ffn4-rope-run/sys-ae6d333-stalls/full.csv", "cd3023acc31625b31cf334ba2cca66a8c75243f6268db88b55caea045d2f9d89"),
    "Cbd": ("physical/resident-ffn4-rope-img01-stage/bd.tcl", "205996f1a7243518e902c99ecb061d7faa4cbb6b7935e7a53307c741e38e614c"),
    "Cbuild": ("physical/resident-ffn4-rope-img01-stage/build.tcl", "3cb5996c81313df3144696191eb8c85d42038508924012cacae65cf6a0ca1349"),
}
BEAT = 16          # bytes per accepted 128-bit HP beat (tb/ffn4/ffn_system.cpp burst check)
PORTS = 4
PROMPT = 6         # positions 0..5; position 5 retires the first delivered token
DECODE = 6         # the single simulated feedback position
TOKENS = 16        # product request length used by KHH2 (16 delivered tokens)
OPS = {14: "head+gather", 16: "projection", 17: "ffn", 11: "attention", 5: "fp32-to-q8"}


def load(key):
    rel, want = PINS[key]
    data = ARCHIVED_INPUTS[key].read_bytes()
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise SystemExit(f"{rel}: sha256 {got} differs from pinned {want}")
    return data.decode()


def src(key, selector):
    return f"{PINS[key][0]}#{selector}"


def trace(key):
    """Per position and per (decode?, op): commands, retired AXI bytes, ticks, ideal ticks.

    Ideal ticks of one command = ceil(max over ports of read bytes / 16): one beat per port
    per tick with all four ports busy only as the command actually striped them.
    """
    pos = defaultdict(lambda: dict(commands=0, read_bytes=0, write_bytes=0, ticks=0, ideal_ticks=0))
    ops = defaultdict(lambda: dict(commands=0, read_bytes=0, ticks=0, ideal_ticks=0))
    port_bytes = defaultdict(lambda: [0] * PORTS)
    pending, summary = {}, None
    for row in csv.reader(load(key).splitlines()):
        if row[0] == "port":
            pending[int(row[3])] = int(row[4])
            port_bytes[int(row[1])][int(row[3])] += int(row[4])
        elif row[0] == "retire":
            p, op = int(row[1]), int(row[3])
            read, write, ticks = int(row[6]), int(row[7]), int(row[10])
            ideal = -(-max(pending.values(), default=0) // BEAT)
            assert sum(pending.values()) == read
            pending = {}
            for bucket, extra in ((pos[p], True), (ops[(p == DECODE, op)], False)):
                bucket["commands"] += 1
                bucket["read_bytes"] += read
                bucket["ticks"] += ticks
                bucket["ideal_ticks"] += ideal
                if extra:
                    bucket["write_bytes"] += write
        elif row[0] == "summary":
            summary = dict(retired=int(row[1]), harness_cycles=int(row[3]))
    assert sorted(pos) == list(range(PROMPT + 1)) and summary["retired"] == 3801
    return pos, ops, port_bytes, summary


def r(x, n=6):
    return float(f"{x:.{n}g}")


def main():
    k = json.loads(load("K"))
    f_khh2 = k["clock_hz_from_pl0_and_mmcm"]
    beats_per_port_call = k["bytes"] // k["calls"] // PORTS // BEAT
    duty = k["calls"] * beats_per_port_call / k["cycles"]          # accepted beats per port per cycle
    assert re.search(r"require_hz \$ctrl 125000000", load("Cbd"))
    assert "Missing 125 MHz routed decoder clock" in load("Cbuild")
    f = 125_000_000
    routed = False  # Historical evidence cutoff recorded in audit.json.

    runs = [json.loads(line) for line in load("R").splitlines()]
    short = [x for x in runs if x["arm"] == "head" and x["prompt"] == "short" and x["round"] in (1, 2, 3)]
    assert len(short) == 3 and all(len(x["prompt_ids"]) == PROMPT and len(x["output_ids"]) == TOKENS for x in short)
    inc_e2e = statistics.median(TOKENS / x["elapsed_s"] for x in short)
    inc_dec = statistics.median((TOKENS - 1) / (x["elapsed_s"] - x["ttft_s"]) for x in short)
    inc_prefill = statistics.median(x["prefill_s"] for x in short)

    n_pos, n_ops, n_ports, n_sum = trace("N")
    s_pos, s_ops, s_ports, s_sum = trace("S")
    assert n_ports == s_ports and all(n_pos[p]["read_bytes"] == s_pos[p]["read_bytes"] for p in n_pos)

    rows = []

    def add(id_, value, unit, formula, sources, **extra):
        rows.append(dict(id=id_, value=value, unit=unit, formula=formula, sources=sources, **extra))

    # --- physical calibration -------------------------------------------------------------
    add("khh2.raw_GBps", r(k["active_fabric_GBps"]), "GB/s", "bytes*f/cycles; head only, 4 HP, 200 MHz",
        [src("K", "bytes,cycles,clock_hz_from_pl0_and_mmcm")],
        denominators=dict(bytes=k["bytes"], cycles=k["cycles"], calls=k["calls"], clock_hz=f_khh2))
    add("khh2.beat_duty", r(duty), "beats/port/cycle", "calls*beats_per_port_call/cycles",
        [src("K", "calls,bytes,cycles")], denominators=dict(beats_per_port_call=beats_per_port_call))
    add("khh2.head_ms", r(k["avg_active_fabric_ms_per_head"]), "ms/head", "cycles/f/calls",
        [src("K", "avg_active_fabric_ms_per_head")])
    add("candidate.clock_hz", f, "Hz", "bd.tcl require_hz; build.tcl demands an 8.0 ns routed clock",
        [src("Cbd", "require_hz $ctrl 125000000"), src("Cbuild", "Missing 125 MHz routed decoder clock")],
        routed_evidence_present=routed)
    add("candidate.fabric_GBps", PORTS * BEAT * f / 1e9, "GB/s", "4 ports * 16 B * 125e6; below KHH2 raw service",
        [src("Cbd", "require_hz"), "full16/designs/gemma_decoder/tb/ffn4/ffn_system.cpp#Port::burst"])

    # --- denominators from the nominal trace ------------------------------------------------
    for p in range(PROMPT + 1):
        d = n_pos[p]
        add(f"trace.position{p}", d["ticks"], "ticks", "sum of issue-to-retire cycles",
            [src("N", f"retire rows, column 2 == {p}"), src("N", f"port rows, column 2 == {p}")],
            denominators=dict(commands=d["commands"], read_bytes=d["read_bytes"], write_bytes=d["write_bytes"],
                              port_read_bytes=n_ports[p], ideal_ticks=d["ideal_ticks"],
                              stalled_ticks=s_pos[p]["ticks"]))
    total = sum(d["ticks"] for d in n_pos.values())
    add("trace.unattributed_ticks", n_sum["harness_cycles"] - total, "ticks",
        "summary cycles - sum(retire ticks): reset, MMIO submit/poll and inter-command gaps; excluded below",
        [src("N", "summary row"), src("N", "retire rows")],
        denominators=dict(harness_cycles=n_sum["harness_cycles"], retire_ticks=total))
    for (dec, op) in sorted(n_ops):
        if not dec:
            continue
        d, s = n_ops[(dec, op)], s_ops[(dec, op)]
        add(f"decode.op{op}", d["ticks"], "ticks", "position 6 ticks by opcode",
            [src("N", f"retire rows, position 6, op {op}"), src("S", f"retire rows, position 6, op {op}")],
            name=OPS.get(op, "small-vector"),
            denominators=dict(commands=d["commands"], read_bytes=d["read_bytes"], ideal_ticks=d["ideal_ticks"],
                              stalled_ticks=s["ticks"], share_of_decode=r(d["ticks"] / n_pos[DECODE]["ticks"], 4)))

    # --- bounds -----------------------------------------------------------------------------
    prefill = range(PROMPT)
    dec = n_pos[DECODE]
    growth = n_pos[DECODE]["ticks"] - n_pos[DECODE - 1]["ticks"]   # per-position tick slope, head on both
    scenarios = {
        # name: (kind, prefill seconds, decode seconds per token, assumption)
        "memory.balanced_ideal": ("memory-only", sum(n_pos[p]["read_bytes"] for p in prefill) / (PORTS * BEAT * f),
                                  dec["read_bytes"] / (PORTS * BEAT * f),
                                  "retired read bytes spread evenly over 4 ports, 1 beat/port/tick, zero compute"),
        "memory.striped_ideal": ("memory-only", sum(n_pos[p]["ideal_ticks"] for p in prefill) / f, dec["ideal_ticks"] / f,
                                 "per-command max-port beats as actually striped, 1 beat/port/tick, zero compute"),
        "memory.striped_khh2_duty": ("memory-only", sum(n_pos[p]["ideal_ticks"] for p in prefill) / f / duty,
                                     dec["ideal_ticks"] / f / duty,
                                     "as above with KHH2's measured beat duty carried from 200 to 125 MHz"),
        "rtl.nominal": ("observed-RTL", sum(n_pos[p]["ticks"] for p in prefill) / f, dec["ticks"] / f,
                        "scheduled ticks with an always-ready zero-latency AXI responder"),
        "rtl.stalled": ("observed-RTL", sum(s_pos[p]["ticks"] for p in prefill) / f, s_pos[DECODE]["ticks"] / f,
                        "same request with the periodic stall responder (R data ready 5/7 of cycles)"),
    }
    for name, (kind, t_pre, t_dec, why) in scenarios.items():
        e2e = TOKENS / (t_pre + (TOKENS - 1) * t_dec)
        extra = {}
        if name == "rtl.nominal":
            grown = sum(dec["ticks"] + growth * i for i in range(TOKENS - 1)) / f
            extra["e2e16_with_linear_tick_growth"] = r(TOKENS / (t_pre + grown), 5)
        add(f"bound.{name}", r(1 / t_dec, 5), "decode tokens/s", "1 / decode seconds",
            [src("N" if "stalled" not in name else "S", "retire and port rows"), src("K", "calls,bytes,cycles"),
             src("Cbd", "require_hz")],
            kind=kind, assumption=why, prefill_ms=r(t_pre * 1e3, 5), decode_ms=r(t_dec * 1e3, 5),
            e2e16_tokens_per_s=r(e2e, 5), vs_incumbent_decode=r(1 / t_dec / inc_dec, 4),
            vs_incumbent_e2e=r(e2e / inc_e2e, 4), **extra)
    add("incumbent.hybrid_short", r(inc_dec, 5), "decode tokens/s",
        "median over rounds 1-3 of 15/(elapsed-ttft); e2e = 16/elapsed; CPU body + four-HP head at 200 MHz",
        [src("R", "arm=head,prompt=short,round in 1..3: ttft_s,elapsed_s,prefill_s")],
        e2e16_tokens_per_s=r(inc_e2e, 5), prefill_ms=r(inc_prefill * 1e3, 5), decode_ms=r(1e3 / inc_dec, 5),
        denominators=dict(runs=3, prompt_tokens=PROMPT, delivered_tokens=TOKENS, decode_tokens=TOKENS - 1))

    # --- priority sizing ----------------------------------------------------------------------
    head = n_ops[(True, 14)]
    khh2_ticks = k["cycles"] / k["calls"] * f / f_khh2          # KHH2 head time expressed in 125 MHz ticks
    t_dec = dec["ticks"] / f
    add("priority1.head_at_khh2_service", r(1 / (t_dec - (head["ticks"] - khh2_ticks) / f), 5), "decode tokens/s",
        "replace op14 ticks with KHH2's measured head time; everything else as rtl.nominal",
        [src("N", "retire rows, position 6, op 14"), src("K", "cycles,calls,clock_hz_from_pl0_and_mmcm")],
        denominators=dict(op14_ticks=head["ticks"], op14_ms=r(head["ticks"] / f * 1e3, 5),
                          op14_ideal_ticks=head["ideal_ticks"], khh2_head_ms=r(k["cycles"] / k["calls"] / f_khh2 * 1e3, 5),
                          saved_ms=r((head["ticks"] - khh2_ticks) / f * 1e3, 5)))
    small = [op for (d, op) in n_ops if d and op not in (14, 16, 17)]
    small_ticks = sum(n_ops[(True, op)]["ticks"] for op in small)
    small_ideal = sum(n_ops[(True, op)]["ideal_ticks"] for op in small)
    add("priority2.small_ops_at_byte_bound", r(1 / (t_dec - (small_ticks - small_ideal) / f), 5), "decode tokens/s",
        "ops other than 14/16/17 reduced to their own byte bound; everything else as rtl.nominal",
        [src("N", "retire rows, position 6, ops " + ",".join(map(str, sorted(small))))],
        denominators=dict(ticks=small_ticks, ideal_ticks=small_ideal,
                          read_bytes=sum(n_ops[(True, op)]["read_bytes"] for op in small),
                          saved_ms=r((small_ticks - small_ideal) / f * 1e3, 5)))

    audit = dict(
        schema="kv260-roofline-r15-calibrated-v1",
        workload=dict(prompt_positions=PROMPT, simulated_decode_positions=1, product_delivered_tokens=TOKENS,
                      e2e16_rule="16 / (positions 0..5 + 15 * position 6); host time zero; decode cost held at position 6"),
        inputs={key: dict(path=rel, sha256=sha) for key, (rel, sha) in PINS.items()},
        rows=rows,
    )
    text = json.dumps(audit, indent=1, sort_keys=True) + "\n"
    out = HERE / "audit.json"
    if "--check" in sys.argv:
        if out.read_text() != text:
            raise SystemExit("audit.json differs from recomputation")
        print("audit.json reproduced")
    else:
        out.write_text(text)
        for row in rows:
            if row["id"].startswith(("bound.", "incumbent.", "priority")):
                print(row["id"], row["value"], row["unit"], row.get("e2e16_tokens_per_s", ""))


if __name__ == "__main__":
    main()
