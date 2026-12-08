"""Layer-major prefill: reuse each projection/FFN weight stream for G prompt positions.

Offline calculation only. Inputs (all read-only, paths below):
  * R19 simulated command cycles of the resident full NPU (per position, per command), ideal 1/1
    and delayed 24/12 memory responders;
  * KHH2 board result (CPU layers, PL head): measured prefill time and decode rate;
  * model byte counts (roofline/model.py figures, recomputed here).
Nothing here is a board or tokens/s measurement of the full NPU.
Run: python3 study.py
"""
import json, collections
from pathlib import Path
HERE = Path(__file__).resolve().parent
EVOLVE = HERE.parents[2] / "kv260-gemma-dma-evolve"
R19 = EVOLVE / "hp0-readline-r19-run"
KHH2 = EVOLVE / "board/khh2/result.json"
CLOCK_HZ = 125e6
PORTS, BEAT = 4, 16
LAYER_WEIGHT_BYTES, LAYERS, HEAD_BYTES = 5918720, 18, 178257920
PROMPTS = {"short": 6, "storage": 28}       # prompt tokens (coordinator's request: 6 and 28)
OUTPUT_TOKENS = 16
STREAM_OPS, LOCAL_HEAD = {16, 17}, 14

def r19(run):
    per = collections.defaultdict(lambda: collections.Counter())
    for line in open(R19 / run / "full.csv"):
        f = line.strip().split(",")
        if f[0] == "retire": per[int(f[1])][int(f[3])] += int(f[-1])
    return per

def position_split(per, pos):
    stream = sum(c for op, c in per[pos].items() if op in STREAM_OPS)
    other = sum(c for op, c in per[pos].items() if op not in STREAM_OPS)
    return stream, other

out = {"inputs": {"r19": str(R19), "khh2": str(KHH2), "clock_MHz": CLOCK_HZ / 1e6}}
min_stream = LAYERS * LAYER_WEIGHT_BYTES / (PORTS * BEAT)          # clocks to pass every layer weight once
out["weight_stream_min_clocks_per_pass"] = min_stream
runs = {}
for run in ("1-1", "24-12"):
    per = r19(run); complete = [p for p in sorted(per) if sum(per[p].values()) > 0.99 * sum(per[0].values())]
    pos = complete[min(2, len(complete) - 1)]
    stream, other = position_split(per, pos)
    growth = (sum(per[3].values()) - sum(per[0].values())) / 3       # attention reads one more key row per position
    runs[run] = {"position_used": pos, "complete_positions": complete, "stream_op_clocks": stream, "other_clocks": other,
                 "position_clocks": stream + other, "stream_share": round(stream / (stream + other), 4),
                 "stream_overhead_clocks": stream - min_stream, "clocks_added_per_later_position": round(growth, 1)}
out["r19_position"] = runs

# ---- model: a group of G positions shares one pass over the weights; everything else is per position.
# shared      = the minimum clocks to pass the weights (bytes / 64 per clock)
# per position= stream overhead (activation load, reductions, result write, GEGLU, command) + all local commands
def prefill_clocks(run, prompt, G):
    r = runs[run]; groups = -(-prompt // G)
    per_pos = r["stream_overhead_clocks"] + r["other_clocks"]
    return groups * min_stream + prompt * per_pos

head_min = HEAD_BYTES / (PORTS * BEAT)                              # clocks, read-rate bound for the LM head
table = []
for run in runs:
    r = runs[run]; decode = r["position_clocks"] + head_min           # one decode step: a position plus the head (lower bound)
    for G in (1, 2, 4, 8):
        row = {"responder": run, "group": G}; tot_t = 0
        for name, p in PROMPTS.items():
            pre = prefill_clocks(run, p, G)
            t = (pre + head_min + (OUTPUT_TOKENS - 1) * decode) / CLOCK_HZ
            row[f"{name}_prefill_ms"] = round(pre / CLOCK_HZ * 1e3, 1); row[f"{name}_request_s"] = round(t, 4)
            row[f"{name}_tokens_per_s"] = round(OUTPUT_TOKENS / t, 3); tot_t += t
        row["both_prompts_tokens_per_s"] = round(2 * OUTPUT_TOKENS / tot_t, 3)
        table.append(row)
    base = next(x for x in table if x["responder"] == run and x["group"] == 1)
    for x in table:
        if x["responder"] == run:
            x["gain_vs_group1_pct"] = round((x["both_prompts_tokens_per_s"] / base["both_prompts_tokens_per_s"] - 1) * 100, 2)
            x["storage_gain_pct"] = round((x["storage_tokens_per_s"] / base["storage_tokens_per_s"] - 1) * 100, 2)
            x["short_gain_pct"] = round((x["short_tokens_per_s"] / base["short_tokens_per_s"] - 1) * 100, 2)
out["projection_full_npu_125MHz"] = {"note": "simulated command cycles plus a read-rate lower bound for the head; not a board result", "rows": table,
                                     "decode_step_ms_lower_bound": {run: round((runs[run]["position_clocks"] + head_min) / CLOCK_HZ * 1e3, 2) for run in runs}}

# ---- measured reference: KHH2 (CPU layers and CPU prefill, head in PL)
k = json.load(open(KHH2))["arms"]["head"]["rounds"]
med = sorted(k, key=lambda r: r["rate"])[len(k) // 2]
ref = {"prefill_s": med["prefill"], "ttft_s": med["ttft"], "decode_tokens_per_s": med["tail"], "both_prompts_tokens_per_s": med["rate"]}
recon = 2 * OUTPUT_TOKENS / sum(med["ttft"][n] + (OUTPUT_TOKENS - 1) / med["tail"] for n in PROMPTS)
ref["reconstructed_rate_check"] = round(recon, 3)
ref["cpu_prefill_ms_per_prompt_token"] = {n: round(med["prefill"][n] / PROMPTS[n] * 1e3, 1) for n in PROMPTS}
out["measured_khh2_cpu_prefill"] = ref

# ---- resources for G lane sets (Yosys xcup mapping, not routed)
lane = json.load(open(HERE / "lane-yosys.json"))["design"]["num_cells_by_type"]
lut = sum(v for n, v in lane.items() if n.startswith("LUT")); dsp = sum(v for n, v in lane.items() if n.startswith("DSP48"))
ACT_BITS, SCORE_BITS, PAIR_BITS = 64 * 272, 2048 * 32, 2 * 2048 * 32
res = {"one_lane": {"lut": lut, "dsp": dsp, "source": "lane-yosys.json (gemma_head_lane, xcup, flattened)"},
       "device": {"lut": 117120, "dsp": 1248, "ramb36": 144}, "per_group_size": []}
for G in (1, 2, 4):
    extra = (G - 1) * PORTS
    bits = G * (PORTS * ACT_BITS + SCORE_BITS + PAIR_BITS)
    res["per_group_size"].append({"group": G, "lanes": G * PORTS, "extra_lanes": extra, "extra_lut": extra * lut, "extra_dsp": extra * dsp,
                                  "extra_lut_share_of_device": round(extra * lut / 117120, 3),
                                  "activation_score_pair_storage_bits": bits, "as_ramb36_equivalent": round(bits / 36864, 1)})
out["resources"] = res
(HERE / "result.json").write_text(json.dumps(out, indent=1) + "\n")
for run in runs: print(run, runs[run])
for x in table: print(x)
print(ref); print(res["per_group_size"])
