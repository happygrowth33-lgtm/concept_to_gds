"""R26 corrected version (v2). The first version (study.py, result.json, README.md) is kept unchanged.

Corrections asked for by Codex after reading v1:
  * the head command (op 14) IS in both R19 full.csv files, at positions 5 and 6; v1 used a read-rate bound;
  * end-to-end time is summed position by position, observed where observed, extrapolated with the
    measured attention slope elsewhere, with all 16 head runs counted;
  * lane replication is separated from serial reuse inside a lane.
Offline only. Run: python3 study2.py
"""
import json, csv, collections, hashlib
from pathlib import Path
HERE = Path(__file__).resolve().parent
EV = HERE.parents[2] / "kv260-gemma-dma-evolve"
FILES = {"r19_1-1": EV / "hp0-readline-r19-run/1-1/full.csv", "r19_24-12": EV / "hp0-readline-r19-run/24-12/full.csv",
         "khh2": EV / "board/khh2/result.json", "position_timing": EV / "full16-lines1-24-12-run/position-timing.csv",
         "queue_plan": EV / "storage16-lines1-24-12-run/queue-plan.json", "lane_yosys": HERE / "lane-yosys.json",
         "v1_script": HERE / "study.py", "v1_result": HERE / "result.json", "v1_readme": HERE / "README.md"}
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
out = {"inputs_sha256": {k: {"path": str(p.relative_to(HERE.parents[2])), "sha256": sha(p)} for k, p in FILES.items()}}
HZ, OUT, LAYERS = 125e6, 16, 18
WEIGHT_PASS = LAYERS * 5918720 / 64                    # clocks to pass the layer weights once at 64 bytes per clock
STREAM = {16, 17}

def load(path):
    cyc = collections.defaultdict(collections.Counter); cnt = collections.defaultdict(collections.Counter)
    for line in open(path):
        f = line.strip().split(",")
        if f[0] == "retire": cyc[int(f[1])][int(f[3])] += int(f[-1]); cnt[int(f[1])][int(f[3])] += 1
    return cyc, cnt

qp = json.load(open(FILES["queue_plan"]))
lengths = {"short": 6, "storage": len(qp["prompt_ids"])}
assert len(qp["expected_ids"]) == OUT
out["lengths"] = {"short_prompt_tokens": 6, "storage_prompt_tokens": lengths["storage"], "output_tokens": OUT,
                  "source": "storage and output count from queue-plan.json; short = first position with a head command in R19 plus one"}

def fit(xs, ys):
    n = len(xs); mx = sum(xs) / n; my = sum(ys) / n
    s = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    return s, my - s * mx

runs = {}
for run in ("1-1", "24-12"):
    cyc, cnt = load(FILES["r19_" + run]); pos = sorted(cyc)
    head_ops = sorted(op for op in cnt[5] if cnt[5][op] != cnt[4][op])            # what a head position adds
    first_head = min(p for p in pos if 14 in cyc[p])
    assert first_head == lengths["short"] - 1
    body = {p: sum(c for op, c in cyc[p].items() if op != 14) - sum(cyc[p][op] - cyc[4][op] for op in head_ops if op != 14 and p >= first_head and op != 11) for p in pos}
    extra = {p: sum(cyc[p].values()) - body[p] for p in pos if p >= first_head}
    att = [cyc[p][11] for p in pos]
    s_att, _ = fit(pos, att); s_body, b0 = fit(pos, [body[p] for p in pos])
    resid = max(abs(body[p] - (b0 + s_body * p)) for p in pos)
    stream = sum(cyc[2][op] for op in STREAM)
    runs[run] = {"positions": pos, "position_clocks": {p: sum(cyc[p].values()) for p in pos}, "commands": {p: sum(cnt[p].values()) for p in pos},
                 "head_position_extra_ops": {op: cnt[5][op] - cnt[4][op] for op in head_ops}, "head_op14_clocks": {p: cyc[p][14] for p in pos if 14 in cyc[p]},
                 "head_position_extra_clocks": extra, "body_clocks": body,
                 "attention_slope_clocks_per_position": round(s_att, 1), "attention_slope_per_layer": round(s_att / LAYERS, 1),
                 "body_fit": {"intercept": round(b0, 1), "slope": round(s_body, 1), "max_residual_clocks": round(resid, 1)},
                 "stream_op_clocks": stream, "stream_overhead_clocks": stream - WEIGHT_PASS, "other_clocks_position2": sum(cyc[2].values()) - stream}
    runs[run]["_fit"] = (s_body, b0, sum(extra.values()) / len(extra))
# RTL check of the slope: the attention descriptor reads 1,024 more bytes per position (4 heads x 256 bytes)
d = {}
for line in open(FILES["r19_24-12"]):
    f = line.strip().split(",")
    if f[0] == "retire" and f[3] == "11" and f[2] == "23": d[int(f[1])] = (int(f[4]), int(f[-1]))
out["attention_descriptor_layer0"] = {p: {"read_bytes": v[0], "clocks": v[1]} for p, v in sorted(d.items())}
assert all(d[p + 1][0] - d[p][0] == 1024 for p in range(6))

# observed spans of the partial 16-output short run (24/12 responder)
pt = [(int(r["position"]), int(r["end_cycle"]) - int(r["start_cycle"]), int(r["gather"])) for r in csv.DictReader(open(FILES["position_timing"]))]
out["position_timing_vs_r19_24-12"] = [{"position": p, "span": s, "r19_command_sum": runs["24-12"]["position_clocks"].get(p), "span_minus_sum": s - runs["24-12"]["position_clocks"][p]} for p, s, g in pt if p in runs["24-12"]["position_clocks"]]
obs = {p: s for p, s, g in pt}
s_obs, b_obs = fit([p for p in obs if p >= 5], [obs[p] for p in obs if p >= 5])
out["position_timing"] = {"observed_positions": sorted(obs), "head_position_slope": round(s_obs, 1),
                          "max_residual": round(max(abs(obs[p] - (b_obs + s_obs * p)) for p in obs if p >= 5), 1)}

def request(run, P, G, mode):
    """clocks for P prompt positions, then 16 outputs (head at positions P-1 .. P+14)."""
    s, b0, head = runs[run]["_fit"]; r = runs[run]; n = P + OUT - 1; src = collections.Counter(); total = 0.0
    for p in range(n):
        if run == "24-12" and P == 6 and p in obs: c = obs[p]; src["observed_span"] += 1          # includes the head where it ran
        elif p in r["position_clocks"] and P == 6: c = r["position_clocks"][p]; src["observed_commands"] += 1
        else: c = b0 + s * p + (head if p >= P - 1 else 0); src["extrapolated"] += 1
        total += c
    saved = 0
    if G > 1:
        groups = -(-P // G); per = WEIGHT_PASS if mode == "port" else r["stream_op_clocks"]
        saved = (P - groups) * per
    return total - saved, dict(src)

rows = []
for run in runs:
    for name, P in lengths.items():
        base, src = request(run, P, 1, "port")
        row = {"responder": run, "prompt": name, "prompt_tokens": P, "positions": P + OUT - 1, "head_runs": OUT, "position_sources": src,
               "G1_clocks": round(base), "G1_seconds": round(base / HZ, 4), "G1_tokens_per_s_PL_only": round(OUT * HZ / base, 3)}
        for label, mode in (("G2_port_model", "port"), ("G2_ceiling_all_stream_clocks_shared", "all")):
            c, _ = request(run, P, 2, mode)
            row[label] = {"seconds": round(c / HZ, 4), "tokens_per_s_PL_only": round(OUT * HZ / c, 3), "gain_pct": round((base / c - 1) * 100, 2)}
        rows.append(row)
    a = [x for x in rows if x["responder"] == run]
    t1 = sum(x["G1_seconds"] for x in a)
    comb = {"responder": run, "prompt": "both", "G1_tokens_per_s_PL_only": round(2 * OUT / t1, 3)}
    for label in ("G2_port_model", "G2_ceiling_all_stream_clocks_shared"):
        t = sum(x[label]["seconds"] for x in a); comb[label] = {"tokens_per_s_PL_only": round(2 * OUT / t, 3), "gain_pct": round((t1 / t - 1) * 100, 2)}
    rows.append(comb)
out["end_to_end_PL_only_host_overhead_unmeasured"] = rows
for r in runs.values(): del r["_fit"]
out["r19"] = runs

# lane cadence: one Q8_0 block is 34 bytes, one beat is 16 bytes
lane = json.load(open(FILES["lane_yosys"]))["design"]["num_cells_by_type"]
lut = sum(v for n, v in lane.items() if n.startswith("LUT")); dsp = sum(v for n, v in lane.items() if n.startswith("DSP48"))
out["lane"] = {"block_bytes": 34, "beat_bytes": 16, "beats_per_block": 34 / 16, "engine_accepts_one_block_per_clock_in_FEED": True,
               "arithmetic_duty_at_full_stream": round(16 / 34, 3), "duty_with_two_positions_per_block": round(32 / 34, 3),
               "one_lane_yosys": {"lut": lut, "dsp": dsp}}
out["options_resource_estimates_unrouted"] = {
    "replicate_lanes_G2": {"extra_lut": 4 * lut, "extra_dsp": 4 * dsp}, "replicate_lanes_G4": {"extra_lut": 12 * lut, "extra_dsp": 12 * dsp},
    "serial_reuse_G2": "not sized; hypothesis: same multipliers, second activation store and accumulator set per lane"}
(HERE / "result-v2.json").write_text(json.dumps(out, indent=1) + "\n")
for run in ("1-1", "24-12"):
    r = runs[run]; print(run, r["head_position_extra_ops"], r["head_op14_clocks"], r["head_position_extra_clocks"], r["attention_slope_clocks_per_position"], r["body_fit"])
print(out["position_timing_vs_r19_24-12"]); print(out["position_timing"])
for x in rows: print(x)
