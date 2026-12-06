"""Analytical design-space matrix, revision 2. See spec.md.

    python3 model.py OUT_DIR [REVIEW_RESULTS_JSON]

Writes matrix.json, kernels.csv and attention.csv, then runs the checks,
including a comparison with the independent review's results.json
(default ../review/results.json).
"""
import csv
import hashlib
import json
import math
import sys
from pathlib import Path

GB = 1e9
WIDTH, FFN, LAYERS, Q_HEADS, KV_HEADS, HEAD_DIM, VOCAB = 640, 2048, 18, 4, 1, 256, 262144
LOCAL_LAYERS, GLOBAL_LAYERS, WINDOW = 15, 3, 512
BEAT_BYTES, PREFIX_BYTES, ROW_BYTES = 16, 688, 680
DSP = 1248
MEMORY_BYTES = (144 * 36864 + 64 * 294912) // 8
KV_ROW_BYTES = HEAD_DIM * 2 * 2                      # one FP16 key row and one FP16 value row

# Supplied by the campaign coordinator for the two-port 213.33 MHz image.
SUPPLIED = {"end_to_end_tokens_per_s": 11.383, "decode_tokens_per_s": 16.21, "inter_token_ms": 61.70,
            "head_ioctl_ms": 26.45, "residual_ms": 35.25, "reported_read_gb_per_s": 6.75,
            "clock_mhz": 213.33, "ports": 2, "slack_ns": 0.032, "lut_fraction": 0.119}

HEAD_BYTES_2PORT = 2 * (PREFIX_BYTES + ROW_BYTES * VOCAB // 2)      # KHH1 mode 3
HEAD_BYTES_4PORT = 4 * (PREFIX_BYTES + ROW_BYTES * VOCAB // 4)      # KHH2 mode 4
HYPOTHETICAL = 4 * BEAT_BYTES * 200e6 * (HEAD_BYTES_2PORT / (SUPPLIED["head_ioctl_ms"] * 1e-3)) / (
    2 * BEAT_BYTES * SUPPLIED["clock_mhz"] * 1e6)

# Sensitivity points. Only the first is tied to a measurement.
RATES = [
    {"label": "6.75", "bytes_per_s": 6.75e9, "ports": 2, "clock_mhz": 213.33, "basis": "derived",
     "meaning": "rounded measured two-port fabric rate"},
    {"label": "10", "bytes_per_s": 10e9, "ports": 4, "clock_mhz": 200.0, "basis": "projected",
     "meaning": "sensitivity point, four ports, unmeasured"},
    {"label": "12.637", "bytes_per_s": HYPOTHETICAL, "ports": 4, "clock_mhz": 200.0, "basis": "projected",
     "meaning": "hypothetical: four ports at the two-port ioctl efficiency, unmeasured"},
    {"label": "12.8", "bytes_per_s": 12.8e9, "ports": 4, "clock_mhz": 200.0, "basis": "projected",
     "meaning": "exact wire ceiling of 4 x 16 bytes x 200 MHz; not reachable with any stall"},
]
# Effective MAC per cycle is a setting, not a property of the device.
MAC_PER_CYCLE = [16, 32, 64, 128, DSP]


def q8(rows, columns):
    return {"bytes": rows * (columns // 32) * 34, "mac": rows * columns}


def total(parts, count=1):
    return {"bytes": count * sum(p["bytes"] for p in parts), "mac": count * sum(p["mac"] for p in parts)}


def weight_kernels():
    float_exact = "bit-exact float32 order required; no certificate"
    q, kv = q8(Q_HEADS * HEAD_DIM, WIDTH), q8(KV_HEADS * HEAD_DIM, WIDTH)
    head = q8(VOCAB, WIDTH)
    return {
        "head_2port_khh1": {"bytes": HEAD_BYTES_2PORT, "weight_bytes": head["bytes"], "mac": head["mac"],
                            "commands_per_op": 1, "commands_fused": 1, "numeric": "q8", "exactness": "certificate"},
        "head_4port_khh2": {"bytes": HEAD_BYTES_4PORT, "weight_bytes": head["bytes"], "mac": head["mac"],
                            "commands_per_op": 1, "commands_fused": 1, "numeric": "q8", "exactness": "certificate"},
        # Fused: one command per layer for matrices that share an input vector.
        "ffn_gate_up": dict(total([q8(FFN, WIDTH)] * 2, LAYERS), commands_per_op=2 * LAYERS, commands_fused=LAYERS,
                            numeric="q8", exactness=float_exact),
        "ffn_down": dict(total([q8(WIDTH, FFN)], LAYERS), commands_per_op=LAYERS, commands_fused=LAYERS,
                         numeric="q8", exactness=float_exact),
        "attn_qkv": dict(total([q, kv, kv], LAYERS), commands_per_op=3 * LAYERS, commands_fused=LAYERS,
                         numeric="q8", exactness=float_exact),
        "attn_out": dict(total([q8(WIDTH, Q_HEADS * HEAD_DIM)], LAYERS), commands_per_op=LAYERS,
                         commands_fused=LAYERS, numeric="q8", exactness=float_exact),
    }


def gate(name, numeric, mac_per_cycle, rate):
    """Resource and timing evidence for running this arithmetic at this rate."""
    if mac_per_cycle == DSP:
        return "open: ideal of one MAC per DSP per cycle, unproven for any datapath"
    if numeric == "fp16":
        return "open: no FP16 MAC, softmax or masking datapath exists"
    if name == "head_2port_khh1" and mac_per_cycle == 32 and rate["label"] == "6.75":
        return "closed: two 16-lane tiles routed at 213.33 MHz and measured on the board"
    if name.startswith("head"):
        return "open: not routed or measured at this lane count and clock"
    return "open: int8 lanes logic-mapped only; float32-exact scaling and accumulation not designed"


def floors(part, rate, mac_per_cycle):
    """PL time is at least max(bytes / B, MAC / R). Both terms are lower bounds."""
    clock = rate["clock_mhz"] * 1e6
    stream = part["bytes"] / rate["bytes_per_s"] * 1e3
    compute = part["mac"] / (mac_per_cycle * clock) * 1e3
    return {"rate_gb_per_s": rate["bytes_per_s"] / GB, "rate_label": rate["label"], "rate_basis": rate["basis"],
            "ports": rate["ports"], "clock_mhz": rate["clock_mhz"], "mac_per_cycle": mac_per_cycle,
            "stream_floor_ms": stream, "compute_floor_ms": compute, "pl_floor_ms": max(stream, compute),
            "binding": "bytes" if stream >= compute else "mac",
            "mac_per_cycle_to_match_stream": part["mac"] / part["bytes"] * rate["bytes_per_s"] / clock,
            # Necessary, not sufficient: overhead, stalls and unproven arithmetic only raise the PL time.
            "cpu_stage_must_exceed_ms": max(stream, compute)}


def attention(context, tile, shared, persistent):
    positions = [min(context, WINDOW)] * LOCAL_LAYERS + [context] * GLOBAL_LAYERS
    streams = 1 if shared else Q_HEADS
    live = sum(positions)
    logical = live * KV_ROW_BYTES * streams
    padded = sum(math.ceil(p / tile) * tile for p in positions) * KV_ROW_BYTES * streams
    resident = live * KV_ROW_BYTES
    return {"context": context, "tile_positions": tile, "kv_head": "shared" if shared else "per query head",
            "kv_storage": "persistent" if persistent else "cold",
            "live_layer_positions": live, "tiles": sum(math.ceil(p / tile) for p in positions),
            "logical_bytes": LAYERS * KV_ROW_BYTES if persistent else logical,
            "bytes": LAYERS * KV_ROW_BYTES if persistent else padded,
            "mac": 2 * Q_HEADS * HEAD_DIM * live, "tile_buffer_bytes": tile * KV_ROW_BYTES,
            "resident_kv_bytes": resident, "raw_bytes_fit_pl_memory": resident <= MEMORY_BYTES,
            "within_measured_n_ctx": context <= 256, "numeric": "fp16",
            "exactness": "bit-exact FP16 and float32 reductions, masks and softmax required; not designed"}


def build(command_overhead_ms):
    kernel_rows, attention_rows = [], []
    for name, kernel in weight_kernels().items():
        for rate in RATES:
            if name == "head_2port_khh1" and rate["ports"] != 2:
                continue
            for setting in MAC_PER_CYCLE:
                row = {"kernel": name, **{k: v for k, v in kernel.items() if k != "numeric"},
                       **floors(kernel, rate, setting), "gate": gate(name, kernel["numeric"], setting, rate),
                       "basis": rate["basis"]}
                # Hypothetical: every command costs what the measured head command cost outside the fabric.
                row["command_overhead_ms_per_op_hypothetical"] = kernel["commands_per_op"] * command_overhead_ms
                row["command_overhead_ms_fused_hypothetical"] = kernel["commands_fused"] * command_overhead_ms
                if name.startswith("head"):
                    row["inter_token_floor_ms_if_residual_unchanged"] = SUPPLIED["residual_ms"] + row["pl_floor_ms"]
                    row["decode_tokens_per_s_upper_bound"] = 1e3 / row["inter_token_floor_ms_if_residual_unchanged"]
                kernel_rows.append(row)
    for context in (32, 512, 2048, 8192):
        for tile in (32, 64, 128):
            for shared in (True, False):
                for persistent in (False, True):
                    case = attention(context, tile, shared, persistent)
                    for rate in RATES:
                        for setting in MAC_PER_CYCLE:
                            attention_rows.append({**{k: v for k, v in case.items() if k != "numeric"},
                                                   **floors(case, rate, setting),
                                                   "gate": gate("attention", "fp16", setting, rate),
                                                   "basis": rate["basis"]})
    return {"revision": 2,
            "units": {"GB": 1e9, "MB": 1e6, "MAC": "one scalar multiply-accumulate", "time": "ms per decoded token"},
            "supplied_calibration": SUPPLIED, "rates": RATES, "mac_per_cycle_settings": MAC_PER_CYCLE,
            "head_stream_bytes": {"unique_weights": q8(VOCAB, WIDTH)["bytes"], "two_port_khh1": HEAD_BYTES_2PORT,
                                  "four_port_khh2": HEAD_BYTES_4PORT},
            "pl_memory_bytes": MEMORY_BYTES, "dsp": DSP,
            "largest_context_whose_raw_kv_bytes_fit": max(
                n for n in range(1, 8193) if attention(n, 32, True, True)["raw_bytes_fit_pl_memory"]),
            "decode_tokens_per_s_upper_bound_with_zero_time_head": 1e3 / SUPPLIED["residual_ms"],
            "command_overhead_ms_measured_for_head_command": command_overhead_ms,
            "kernels": kernel_rows, "attention": attention_rows}


def close(a, b, tolerance=1e-9):
    return abs(a - b) <= tolerance * max(abs(a), abs(b), 1.0)


def check(matrix, review):
    kernels, rows = matrix["kernels"], matrix["kernels"] + matrix["attention"]
    pick = lambda name, label, setting: next(r for r in kernels if (r["kernel"], r["rate_label"], r["mac_per_cycle"])
                                             == (name, label, setting))
    assert matrix["head_stream_bytes"] == {"unique_weights": 178257920, "two_port_khh1": 178259296,
                                           "four_port_khh2": 178260672}
    assert sum(k["weight_bytes"] if "weight_bytes" in k else k["bytes"] for n, k in weight_kernels().items()
               if n != "head_4port_khh2") == 284794880
    s = matrix["supplied_calibration"]
    assert abs(s["head_ioctl_ms"] + s["residual_ms"] - s["inter_token_ms"]) < 5e-3
    assert abs(1e3 / s["inter_token_ms"] - s["decode_tokens_per_s"]) < 0.01
    assert abs(HYPOTHETICAL / GB - 12.637) < 5e-4 and HYPOTHETICAL < 12.8e9
    for row in rows:
        assert row["basis"] in ("derived", "projected") and row["gate"].split(":")[0] in ("open", "closed")
        assert row["pl_floor_ms"] == max(row["stream_floor_ms"], row["compute_floor_ms"])
        assert row["cpu_stage_must_exceed_ms"] >= row["pl_floor_ms"] > 0
        assert all(math.isfinite(row[k]) for k in ("stream_floor_ms", "compute_floor_ms"))
        assert not any("overlap" in key for key in row)
        assert (row["binding"] == "mac") == (row["mac_per_cycle"] < row["mac_per_cycle_to_match_stream"])
    assert sum(r["gate"].startswith("closed") for r in rows) == 1
    for row in kernels:      # bounds tighten monotonically with rate and with MAC per cycle
        assert row["commands_fused"] <= row["commands_per_op"]
        if "decode_tokens_per_s_upper_bound" in row:
            assert row["decode_tokens_per_s_upper_bound"] < matrix["decode_tokens_per_s_upper_bound_with_zero_time_head"]
    for name in ("head_4port_khh2", "ffn_gate_up", "ffn_down", "attn_qkv", "attn_out"):
        series = [pick(name, label, 128)["pl_floor_ms"] for label in ("6.75", "10", "12.637", "12.8")]
        assert series == sorted(series, reverse=True)
        series = [pick(name, "12.8", n)["compute_floor_ms"] for n in MAC_PER_CYCLE]
        assert series == sorted(series, reverse=True)
    assert (pick("ffn_gate_up", "10", 32)["commands_per_op"], pick("ffn_gate_up", "10", 32)["commands_fused"]) == (36, 18)
    assert (pick("attn_qkv", "10", 32)["commands_per_op"], pick("attn_qkv", "10", 32)["commands_fused"]) == (54, 18)
    assert matrix["largest_context_whose_raw_kv_bytes_fit"] == 164
    cold = [r for r in matrix["attention"] if r["kv_storage"] == "cold"]
    assert all(r["bytes"] >= r["logical_bytes"] for r in cold)
    for row in cold:
        twin = next(r for r in cold if r["kv_head"] != row["kv_head"] and all(
            r[k] == row[k] for k in ("context", "tile_positions", "rate_label", "mac_per_cycle")))
        assert row["mac"] == twin["mac"] and max(row["bytes"], twin["bytes"]) == 4 * min(row["bytes"], twin["bytes"])

    # Independent review: measured counters and its own arithmetic.
    seen = review["observed"]["213"]
    assert seen["bytes_each"] == HEAD_BYTES_2PORT and seen["ports"] == 2
    assert abs(seen["mean_ioctl_ms"] - s["head_ioctl_ms"]) < 0.01
    assert abs(seen["weighted_fabric_GB_s"] - s["reported_read_gb_per_s"]) < 0.005
    measured_rate = seen["weighted_fabric_GB_s"] * GB
    floor_at_measured_rate = HEAD_BYTES_2PORT / measured_rate * 1e3
    assert close(floor_at_measured_rate, seen["mean_fabric_ms"], 1e-6)       # the floor is met, not beaten
    assert floor_at_measured_rate <= seen["mean_ioctl_ms"]
    assert measured_rate <= 2 * BEAT_BYTES * seen["fabric_hz_derived"]
    assert close(matrix["command_overhead_ms_measured_for_head_command"], seen["mean_non_fabric_ioctl_ms"])
    four = review["unmeasured_head_four_port"]
    assert four["stream_bytes"] == HEAD_BYTES_4PORT and four["full_head_unique_weights_bytes"] == 178257920
    for label, key in (("6.75", "6.75"), ("10", "10.0"), ("12.8", "12.8")):
        assert close(pick("head_4port_khh2", label, 128)["stream_floor_ms"], four["ideal_read_ms_by_decimal_GB_s"][key])
    compared = 0
    for theirs in review["attention_model"]["rows"]:
        for label, key in (("6.75", "6.75"), ("10", "10.0"), ("12.8", "12.8")):
            mine = next(r for r in cold if r["kv_head"] == "shared" and r["rate_label"] == label
                        and r["mac_per_cycle"] == 128 and r["context"] == theirs["decode_length_including_newest"]
                        and r["tile_positions"] == theirs["tile_positions"])
            assert mine["live_layer_positions"] == theirs["live_layer_positions"]
            assert mine["tiles"] == theirs["tiles_all_layers"] and mine["mac"] == theirs["QK_plus_PV_macs"]
            assert mine["logical_bytes"] == theirs["logical_KV_read_bytes"]
            assert mine["bytes"] == theirs["full_tile_KV_read_bytes"]
            assert close(mine["stream_floor_ms"], theirs["ideal_padded_read_ms_by_decimal_GB_s"][key])
            assert close(mine["logical_bytes"] / mine["rate_gb_per_s"] / 1e6, theirs["ideal_read_ms_by_decimal_GB_s"][key])
            compared += 1
    return ("PASS: %d kernel rows and %d attention rows; identities, bound direction and monotonicity hold; "
            "head bytes, measured two-port counters, four-port read floors and %d attention points agree with the "
            "independent review" % (len(kernels), len(matrix["attention"]), compared))


def write_csv(path, rows):
    fields = []
    for row in rows:
        fields += [key for key in row if key not in fields]
    with open(path, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in row.items()})


if __name__ == "__main__":
    out = Path(sys.argv[1])
    review_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent.parent / "review" / "results.json"
    raw = review_path.read_bytes()
    review = json.loads(raw)
    matrix = build(review["observed"]["213"]["mean_non_fabric_ioctl_ms"])
    matrix["review_results_sha256"] = hashlib.sha256(raw).hexdigest()
    verdict = check(matrix, review)
    out.mkdir(parents=True, exist_ok=True)
    (out / "matrix.json").write_text(json.dumps(matrix, indent=1) + "\n")
    write_csv(out / "kernels.csv", matrix["kernels"])
    write_csv(out / "attention.csv", matrix["attention"])
    print(verdict)
