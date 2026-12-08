"""Recompute the board rates and the selected resident trace's transport-only floor."""
import csv
import gzip
import hashlib
import io
import json
import subprocess
from itertools import groupby
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
CAMPAIGN = HERE.parent
SHORT = "c9e44e1f978a7596c35abc9ca2a3c600aed4aaa8"
STORAGE = "f0da16387295273d874e0f2a6173803bdacd23d7"


def file_at(rev, prompt, name):
    path = f"designs/gemma_decoder/tb/ffn4/evidence/{prompt}16-lines1-24-12"
    return subprocess.check_output(["git", "-C", HERE, "show", f"{rev}:{path}/{name}"])


def pair_rate(pair):
    return [32 / sum(p["elapsed_s"] for p in pair),
            30 / sum(p["elapsed_s"] - p["ttft_s"] for p in pair)]


def median_pair_rates(rounds):
    return list(map(median, zip(*map(pair_rate, rounds))))


def board():
    gen = json.loads((CAMPAIGN / "gen23/cacheable-return/measured-results.shareable.json").read_bytes())
    control = CAMPAIGN / "roofline/khh2-libc18-control"
    khh_rows = [r for r in map(json.loads, (control / "requests.jsonl").read_text().splitlines())
                if r["arm"] == "head" and r["round"] > 0]
    khh_rounds = [[r for r in khh_rows if r["round"] == i] for i in (1, 2, 3)]
    assert all({r["prompt"] for r in p} == {"short", "storage"} for p in khh_rounds)
    heads = [h for r in khh_rows for h in r["head_dma"] if h["phase"] in ("prefill", "decode")]
    calls, size, ticks = (sum(h[k] for h in heads) for k in ("calls", "bytes", "cycles"))
    assert calls == 96 and size == calls * 178260672
    rates = {"khh2": median_pair_rates(khh_rounds)}
    for arm, a in gen["arms"].items():
        rates["gen3b_" + arm] = median_pair_rates([list(r["prompt"].values()) for r in a["raw_prompt_metrics"]])
    return {"rates_delivered_post_first": rates, "khh2_scored_head_calls": calls,
            "khh2_head_read_bytes": size, "khh2_active_cycles": ticks,
            "khh2_active_GB_s": size * 199999998 / ticks / 1e9}


def resident(rev, prompt, prefill_positions):
    result = json.loads(file_at(rev, prompt, "result.json"))
    assert result["complete"] and result["input_positions"] == prefill_positions + 15 and result["feedback_edges"] == 15
    assert result["source_binding"]["physical_stage_revision"] == "cb952992c6248db7253c5cc91efaf6c4eefbde1d"
    axi = gzip.decompress(file_at(rev, prompt, "axi.csv.gz"))
    assert hashlib.sha256(axi).hexdigest() == result["raw_sha256"]["axi.csv"]
    rows = csv.DictReader(io.StringIO(axi.decode("ascii")))
    mmio = result["mmio_intervals"]
    sum_hp = [[0, 0] for _ in range(4)]
    counts = 0
    phases = {k: {"read_B": 0, "write_payload_B": 0, "max_port_direction_beats": 0}
              for k in ("prefill_through_first", "post_first")}
    for key, group in groupby(rows, lambda r: (int(r["position"]), int(r["pc"]))):
        ports = list(group)
        assert [int(r["hp"]) for r in ports] == list(range(4))
        counts += 1
        phase = phases["post_first" if key[0] >= prefill_positions else "prefill_through_first"]
        for r, total in zip(ports, sum_hp):
            rd, wr = 16 * int(r["r"]), int(r["wbytes"])
            phase["read_B"] += rd
            phase["write_payload_B"] += wr
            total[0] += rd
            total[1] += wr
        phase["max_port_direction_beats"] += max(max(int(r["r"]), int(r["w"])) for r in ports)
    assert counts == result["retirements"] and sum_hp == [p[:2] for p in result["hp_read_write_ar_b"]]
    phases["prompt_to_final"] = {k: sum(p[k] for p in phases.values()) for k in next(iter(phases.values()))}
    for phase, n, ticks in [("prefill_through_first", 1, mmio["prompt_to_first_output_cycles"]),
                            ("post_first", 15, mmio["post_first_to_final_cycles"]),
                            ("prompt_to_final", 16, mmio["prompt_to_final_cycles"])]:
        p = phases[phase]
        p["mmio_clocks"] = ticks
        p["mmio_tokens_s_at_assumed_125MHz"] = n * 125000000 / ticks
        p["wire_only_tokens_s_upper_at_125MHz"] = n * 125000000 / p["max_port_direction_beats"]
    return {"clock_assumption_Hz": 125000000, "commands": counts,
            "excluded_startup_clocks": mmio["startup_cycles"], "phases": phases}


if __name__ == "__main__":
    short = resident(SHORT, "short", 6)
    storage = resident(STORAGE, "storage", 28)
    pair = {}
    for phase, tokens in (("prompt_to_final", 32), ("post_first", 30)):
        observations = [r["phases"][phase] for r in (short, storage)]
        clocks = sum(x["mmio_clocks"] for x in observations)
        beats = sum(x["max_port_direction_beats"] for x in observations)
        pair[phase] = {"tokens": tokens, "summed_mmio_clocks": clocks,
                       "mmio_tokens_s_at_assumed_125MHz": tokens * 125000000 / clocks,
                       "wire_only_tokens_s_upper_at_125MHz": tokens * 125000000 / beats}
    print(json.dumps({"board": board(), "img03_short_rtl": short, "img03_storage_rtl": storage,
                      "img03_short_storage_rtl": pair}, indent=2, sort_keys=True))
