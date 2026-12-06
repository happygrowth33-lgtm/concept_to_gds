"""Analytical design-space matrix. See spec.md.

    python3 model.py OUT_DIR        writes matrix.json, kernels.csv, attention.csv
    python3 model.py --check        runs the validity checks only
"""
import csv
import json
import math
import sys
from pathlib import Path

GB, MB = 1e9, 1e6
WIDTH, FFN, LAYERS, Q_HEADS, KV_HEADS, HEAD_DIM, VOCAB = 640, 2048, 18, 4, 1, 256, 262144
LOCAL_LAYERS, GLOBAL_LAYERS, WINDOW = 15, 3, 512
BEAT_BYTES = 16
ACTIVATION_BYTES_PER_PORT = 688
DSP = 1248
MEMORY_BYTES = (144 * 36864 + 64 * 294912) // 8
FP16 = 2

MEASURED = {"end_to_end_tokens_per_s": 11.383, "decode_tokens_per_s": 16.21, "inter_token_ms": 61.70,
            "head_ioctl_ms": 26.45, "residual_ms": 35.25, "reported_read_gb_per_s": 6.75,
            "clock_mhz": 213.33, "ports": 2, "slack_ns": 0.032, "lut_fraction": 0.119}


def q8(rows, columns):
    return {"bytes": rows * (columns // 32) * 34, "mac": rows * columns}


def add(*parts):
    return {"bytes": sum(p["bytes"] for p in parts), "mac": sum(p["mac"] for p in parts)}


def scale(part, count):
    return {"bytes": part["bytes"] * count, "mac": part["mac"] * count}


def weight_kernels():
    q, k, v = q8(Q_HEADS * HEAD_DIM, WIDTH), q8(KV_HEADS * HEAD_DIM, WIDTH), q8(KV_HEADS * HEAD_DIM, WIDTH)
    return {
        "head": dict(q8(VOCAB, WIDTH), commands=1, exactness="certificate"),
        "ffn_gate_up": dict(scale(add(q8(FFN, WIDTH), q8(FFN, WIDTH)), LAYERS), commands=2 * LAYERS,
                            exactness="bit-exact float32 order required"),
        "ffn_down": dict(scale(q8(WIDTH, FFN), LAYERS), commands=LAYERS,
                         exactness="bit-exact float32 order required"),
        "attn_qkv": dict(scale(add(q, k, v), LAYERS), commands=3 * LAYERS,
                         exactness="bit-exact float32 order required"),
        "attn_out": dict(scale(q8(WIDTH, Q_HEADS * HEAD_DIM), LAYERS), commands=LAYERS,
                         exactness="bit-exact float32 order required"),
    }


def transports():
    theory2 = MEASURED["ports"] * BEAT_BYTES * MEASURED["clock_mhz"] * 1e6
    head_bytes = q8(VOCAB, WIDTH)["bytes"] + MEASURED["ports"] * ACTIVATION_BYTES_PER_PORT
    measured_rate = head_bytes / (MEASURED["head_ioctl_ms"] * 1e-3)
    efficiency = measured_rate / theory2
    theory4 = 4 * BEAT_BYTES * 200e6
    return {
        "2p213": {"ports": 2, "clock_mhz": 213.33, "ceiling_gb_per_s": theory2 / GB,
                  "rate_gb_per_s": measured_rate / GB, "efficiency": efficiency, "basis": "measured"},
        "4p200": {"ports": 4, "clock_mhz": 200.0, "ceiling_gb_per_s": theory4 / GB,
                  "rate_gb_per_s": theory4 * efficiency / GB, "efficiency": efficiency, "basis": "projected"},
    }


def bound(part, transport):
    """max(bytes / B, MAC / R) in ms, with R = one MAC per DSP per cycle."""
    clock = transport["clock_mhz"] * 1e6
    stream_ms = part["bytes"] / (transport["rate_gb_per_s"] * GB) * 1e3
    compute_ms = part["mac"] / (DSP * clock) * 1e3
    keep_up = part["mac"] / part["bytes"] * transport["ports"] * BEAT_BYTES
    return {"stream_ms": stream_ms, "compute_ms": compute_ms, "lower_bound_ms": max(stream_ms, compute_ms),
            "binding": "bytes" if stream_ms >= compute_ms else "mac",
            "gmac_per_s_to_match_stream": part["mac"] / (stream_ms * 1e-3) / 1e9,
            "multipliers_to_match_stream": math.ceil(keep_up)}


def attention(context, tile, shared, persistent):
    positions = [min(context, WINDOW)] * LOCAL_LAYERS + [context] * GLOBAL_LAYERS
    row_bytes = HEAD_DIM * FP16 * 2                     # one key row and one value row
    streams = 1 if shared else Q_HEADS
    padded = [math.ceil(p / tile) * tile for p in positions]
    mac = sum(2 * Q_HEADS * HEAD_DIM * p for p in positions)
    resident = sum(positions) * row_bytes
    if persistent:
        step_bytes = LAYERS * row_bytes                 # append the new position only
    else:
        step_bytes = sum(padded) * row_bytes * streams
    return {"context": context, "tile_positions": tile, "kv_head": "shared" if shared else "per query head",
            "kv_storage": "persistent" if persistent else "cold",
            "bytes": step_bytes, "unpadded_bytes": sum(positions) * row_bytes * streams, "mac": mac,
            "tiles": sum(math.ceil(p / tile) for p in positions), "tile_buffer_bytes": tile * row_bytes,
            "resident_bytes": resident, "resident_fits_pl_memory": resident <= MEMORY_BYTES,
            "feasible": resident <= MEMORY_BYTES if persistent else True,
            "within_measured_n_ctx": context <= 256,
            "exactness": "bit-exact FP16/float32 reductions and softmax required"}


def build():
    links = transports()
    kernels = weight_kernels()
    rows = []
    for name, kernel in kernels.items():
        for label, link in links.items():
            b = bound(kernel, link)
            row = {"kernel": name, "transport": label, "bytes": kernel["bytes"], "mac": kernel["mac"],
                   "commands_per_token": kernel["commands"], "exactness": kernel["exactness"], **b,
                   "cpu_break_even_ms_overlap_0": b["lower_bound_ms"],
                   "cpu_break_even_ms_overlap_0.5": b["lower_bound_ms"] * 0.5,
                   "break_even_share_of_measured_residual": b["lower_bound_ms"] / MEASURED["residual_ms"],
                   "basis": "measured" if name == "head" and label == "2p213" else
                            ("derived" if label == "2p213" else "projected")}
            if name == "head":
                head_ms = (kernel["bytes"] + link["ports"] * ACTIVATION_BYTES_PER_PORT) / (link["rate_gb_per_s"] * GB) * 1e3
                row["head_ms"] = head_ms
                row["inter_token_ms"] = MEASURED["residual_ms"] + head_ms
                row["decode_tokens_per_s"] = 1e3 / row["inter_token_ms"]
            rows.append(row)
    attention_rows = []
    for context in (32, 512, 2048, 8192):
        for tile in (32, 64, 128):
            for shared in (True, False):
                for persistent in (False, True):
                    case = attention(context, tile, shared, persistent)
                    for label, link in links.items():
                        b = bound(case, link)
                        if persistent:      # no weight stream to keep up with; arithmetic is the only limit
                            b["multipliers_to_match_stream"] = b["gmac_per_s_to_match_stream"] = None
                        attention_rows.append({**case, "transport": label, **b,
                                               "cpu_break_even_ms_overlap_0": b["lower_bound_ms"],
                                               "cpu_break_even_ms_overlap_0.5": b["lower_bound_ms"] * 0.5,
                                               "basis": "derived" if label == "2p213" else "projected"})
    total = add(*[{"bytes": k["bytes"], "mac": k["mac"]} for k in kernels.values()])
    return {"units": {"GB": 1e9, "MB": 1e6, "MAC": "one scalar multiply-accumulate", "time": "ms per decoded token"},
            "measured": MEASURED, "transports": links, "weight_totals": total,
            "pl_memory_bytes": MEMORY_BYTES, "dsp": DSP,
            "largest_context_with_persistent_kv": max(n for n in range(1, 8193) if attention(n, 32, True, True)["feasible"]),
            "head_zero_time_ceiling_tokens_per_s": 1e3 / MEASURED["residual_ms"],
            "kernels": rows, "attention": attention_rows}


def check(matrix):
    kernels = {(r["kernel"], r["transport"]): r for r in matrix["kernels"]}
    links = matrix["transports"]
    assert kernels[("head", "2p213")]["bytes"] == 178257920 and kernels[("head", "2p213")]["mac"] == 167772160
    assert matrix["weight_totals"] == {"bytes": 284794880, "mac": 268042240}
    assert all(abs(r["mac"] / r["bytes"] - 32 / 34) < 1e-12 for r in matrix["kernels"])
    m = matrix["measured"]
    assert abs(m["head_ioctl_ms"] + m["residual_ms"] - m["inter_token_ms"]) < 5e-3
    assert abs(1e3 / m["inter_token_ms"] - m["decode_tokens_per_s"]) < 0.01
    assert abs(links["2p213"]["rate_gb_per_s"] - m["reported_read_gb_per_s"]) / m["reported_read_gb_per_s"] < 0.01
    assert 0.9 < links["2p213"]["efficiency"] <= 1.0
    assert links["2p213"]["rate_gb_per_s"] <= links["2p213"]["ceiling_gb_per_s"]
    assert abs(links["4p200"]["ceiling_gb_per_s"] - 12.8) < 1e-9
    head = kernels[("head", "2p213")]
    assert abs(head["head_ms"] - m["head_ioctl_ms"]) < 1e-6           # calibration closes
    assert abs(head["decode_tokens_per_s"] - m["decode_tokens_per_s"]) < 0.01
    for row in matrix["kernels"] + matrix["attention"]:
        assert row["basis"] in ("measured", "derived", "projected")
        assert row["lower_bound_ms"] >= row["stream_ms"] and row["lower_bound_ms"] >= row["compute_ms"]
        assert all(math.isfinite(v) and v >= 0 for v in (row["stream_ms"], row["compute_ms"]))
        if row["multipliers_to_match_stream"] is None:
            assert row["kv_storage"] == "persistent" and row["binding"] == "mac"
        else:
            assert row["multipliers_to_match_stream"] <= matrix["dsp"]
    for name in ("head", "ffn_gate_up", "ffn_down", "attn_qkv", "attn_out"):
        assert kernels[(name, "4p200")]["lower_bound_ms"] < kernels[(name, "2p213")]["lower_bound_ms"]
    assert sum(r["basis"] == "measured" for r in matrix["kernels"]) == 1
    cold = [r for r in matrix["attention"] if r["kv_storage"] == "cold" and r["transport"] == "2p213"]
    for row in cold:
        assert row["bytes"] >= row["unpadded_bytes"]
        assert row["bytes"] - row["unpadded_bytes"] < LAYERS * row["tile_positions"] * 1024 * (1 if row["kv_head"] == "shared" else 4)
    for tile in (32, 64, 128):
        series = [r["bytes"] for r in cold if r["tile_positions"] == tile and r["kv_head"] == "shared"]
        assert series == sorted(series)
    shared = next(r for r in cold if r["context"] == 8192 and r["tile_positions"] == 32 and r["kv_head"] == "shared")
    assert shared["unpadded_bytes"] == (15 * 512 + 3 * 8192) * 1024 and shared["mac"] == (15 * 512 + 3 * 8192) * 2048
    split = next(r for r in cold if r["context"] == 8192 and r["tile_positions"] == 32 and r["kv_head"] != "shared")
    assert split["bytes"] == 4 * shared["bytes"] and split["mac"] == shared["mac"]
    limit = matrix["largest_context_with_persistent_kv"]
    assert limit == 164 and not attention(limit + 1, 32, True, True)["feasible"]
    assert all(r["feasible"] == (r["context"] <= limit) for r in matrix["attention"] if r["kv_storage"] == "persistent")
    return "PASS: %d kernel rows and %d attention rows; identities, calibration closure, bounds and monotonicity hold" % (
        len(matrix["kernels"]), len(matrix["attention"]))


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
    matrix = build()
    verdict = check(matrix)
    if sys.argv[1:] != ["--check"]:
        out = Path(sys.argv[1])
        out.mkdir(parents=True, exist_ok=True)
        (out / "matrix.json").write_text(json.dumps(matrix, indent=1) + "\n")
        write_csv(out / "kernels.csv", matrix["kernels"])
        write_csv(out / "attention.csv", matrix["attention"])
    print(verdict)
