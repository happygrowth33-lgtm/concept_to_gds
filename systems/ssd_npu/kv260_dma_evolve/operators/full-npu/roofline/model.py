"""Full-model roofline for Gemma 3 270M Q8_0 on KV260. Calculation only.

Every time is a lower bound: bytes read from DDR divided by a read rate, plus
measured CPU time where a contract leaves work on the CPU. Rows say whether a
number is measured or projected. Run: python3 model.py
"""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REVIEW = HERE.parents[1] / "offline-matrix/review/results.json"

# ---- model shape (GGUF e00cf795...4881)
WIDTH, FFN, LAYERS, VOCAB, QDIM, KVDIM = 640, 2048, 18, 262144, 1024, 256
LOCAL_LAYERS, GLOBAL_LAYERS, WINDOW = 15, 3, 512
def q8_bytes(rows, n):                      # 34-byte block per 32 inputs
    return rows * (n // 32) * 34
OPS = {"attn_q": q8_bytes(QDIM, WIDTH), "attn_k": q8_bytes(KVDIM, WIDTH), "attn_v": q8_bytes(KVDIM, WIDTH),
       "attn_output": q8_bytes(WIDTH, QDIM), "ffn_gate": q8_bytes(FFN, WIDTH), "ffn_up": q8_bytes(FFN, WIDTH),
       "ffn_down": q8_bytes(WIDTH, FFN)}
LAYER_BYTES = sum(OPS.values())
HEAD_BYTES = q8_bytes(VOCAB, WIDTH)
WEIGHT_BYTES = LAYERS * LAYER_BYTES + HEAD_BYTES
assert (LAYER_BYTES, HEAD_BYTES, WEIGHT_BYTES) == (5918720, 178257920, 284794880)

def kv_bytes(context, bytes_per_value=2):
    """Key and value rows re-read from DDR for one token. FP16 by default (assumption)."""
    positions = LOCAL_LAYERS * min(context, WINDOW) + GLOBAL_LAYERS * context
    return positions * 2 * KVDIM * bytes_per_value

# ---- measured calibration (offline-matrix/review/results.json, two ports)
review = json.loads(REVIEW.read_text())["observed"]
M200, M213 = review["200"], review["213"]
RATE_2P200 = M200["weighted_fabric_GB_s"]          # 6.3846
RATE_2P213 = M213["weighted_fabric_GB_s"]          # 6.7511
EFFICIENCY = M213["port_ceiling_fraction"]         # 0.98893 of 16 bytes per cycle per port
ITL_MS, HEAD_IOCTL_MS = 61.70, 26.45               # coordinator-supplied decode calibration, 2 ports 213 MHz
RESIDUAL_MS = ITL_MS - HEAD_IOCTL_MS               # 35.25 ms on the CPU
DECODE_TOK_S = 16.21
HEAD_STREAM_2P = M213["bytes_each"]                # 178,259,296 including two activation prefixes
HEAD_STREAM_4P = 178260672

RATES = [
    ("2 ports 200 MHz", RATE_2P200, "measured"),
    ("2 ports 213 MHz", RATE_2P213, "measured"),
    ("10 GB/s", 10.0, "sensitivity"),
    ("4 ports 200 MHz at measured efficiency", 4 * 16 * 200e6 * EFFICIENCY / 1e9, "projected"),
    ("4 ports 200 MHz wire ceiling", 12.8, "ceiling"),
]
CONTEXTS = [32, 512, 2048, 8192]

CONTRACTS = {
    "A_exact_head_only": "Current campaign contract. Head in PL with certificate, 18 layers on CPU. Exact scores.",
    "B_token_identity_full": "All operators in PL, Q24.40 products. Needs assumption A1 (token identity). Separate contract.",
    "C_bit_exact_full": "All operators in PL replaying CPU float32 order. Same bytes as B. No design or resource evidence. Separate contract.",
    "D_head_ffn_assumed": "Head and FFN in PL, attention on CPU. CPU share assumed proportional to weight bytes. Not measured.",
}
FFN_BYTES = LAYERS * (OPS["ffn_gate"] + OPS["ffn_up"] + OPS["ffn_down"])
ATTN_WEIGHT_BYTES = LAYERS * LAYER_BYTES - FFN_BYTES

def bound(contract, rate, context):
    """(bytes read by the PL, lower-bound ms per token, basis)"""
    gbs = rate * 1e9
    if contract == "A_exact_head_only":
        b = HEAD_STREAM_4P if rate > 8 else HEAD_STREAM_2P
        return b, b / gbs * 1e3 + RESIDUAL_MS, "PL read bound + measured CPU residual (context of the calibration run only)"
    if contract in ("B_token_identity_full", "C_bit_exact_full"):
        b = WEIGHT_BYTES + kv_bytes(context)
        return b, b / gbs * 1e3, "PL read bound only; operator latency and control not included"
    b = HEAD_BYTES + FFN_BYTES
    cpu = RESIDUAL_MS * ATTN_WEIGHT_BYTES / (LAYERS * LAYER_BYTES)
    return b, b / gbs * 1e3 + cpu, "PL read bound + ASSUMED CPU share (bytes-proportional)"

rows = []
for contract in CONTRACTS:
    for name, rate, kind in RATES:
        for context in (CONTEXTS if contract in ("B_token_identity_full", "C_bit_exact_full") else [None]):
            b, ms, basis = bound(contract, rate, context)
            rows.append({"contract": contract, "read_rate": name, "read_rate_GB_s": round(rate, 4), "rate_basis": kind,
                         "context_tokens": context if context else "calibration run",
                         "pl_bytes_per_token": b, "pl_mac_per_token": round(b * 32 / 34),
                         "min_ms_per_token": round(ms, 3), "max_tokens_per_s": round(1e3 / ms, 3),
                         "ratio_to_measured_16.21": round(1e3 / ms / DECODE_TOK_S, 3), "basis": basis})

# ---- required read rate for a target token rate
targets = [DECODE_TOK_S, 20.0, 25.0, 2 * DECODE_TOK_S, 40.0]
required = []
for t in targets:
    period = 1e3 / t
    a = None if period <= RESIDUAL_MS else HEAD_STREAM_4P / ((period - RESIDUAL_MS) * 1e-3) / 1e9
    rec = {"target_tokens_per_s": t, "A_exact_head_only_GB_s": None if a is None else round(a, 3)}
    for c in CONTEXTS:
        rec[f"B_or_C_full_context_{c}_GB_s"] = round((WEIGHT_BYTES + kv_bytes(c)) * t / 1e9, 3)
    required.append(rec)

measured_point = {"contract": "A_exact_head_only", "read_rate_GB_s": round(RATE_2P213, 4), "ms_per_token": ITL_MS,
                  "tokens_per_s": DECODE_TOK_S, "head_ioctl_ms": HEAD_IOCTL_MS, "cpu_residual_ms": RESIDUAL_MS,
                  "source": "coordinator calibration, 2 ports 213.33 MHz, warm batch 1 decode"}
# model check against the measured point
predicted = bound("A_exact_head_only", RATE_2P213, None)[1]
assert abs(predicted - ITL_MS) < 0.1, predicted

resources = {
    "device": {"lut": 117120, "ff": 234240, "dsp": 1248, "ramb36": 144, "uram": 64},
    "four_projection_engines_fix1_routed_125MHz": {"lut": 14915, "ff": 11540, "dsp": 8,
        "source": "ffn-fixes/physical/ffn-bist-fix1-125/out/kernel-utilization.rpt",
        "timing": "+2.727 ns at 125 MHz; -0.273 ns at 200 MHz on the same route"},
    "engine_keeps_up_with_port": "simulated: 4 engines accept 2,788,032 bytes in 43,574 clocks = 15.996 bytes per clock per engine",
    "assumption_one_engine_per_port": True,
    "not_estimated": ["norm", "GELU", "softmax", "RoPE", "requantizer", "KV cache controller", "sequencer", "AXI shell for 4 ports"],
    "four_port_read_rate": "no measured value found in the evidence read for this model; rows above 6.7511 GB/s are projections",
}
out = {"model_bytes": {"per_layer": OPS, "layer_total": LAYER_BYTES, "layers_total": LAYERS * LAYER_BYTES,
                       "head": HEAD_BYTES, "all_weights": WEIGHT_BYTES,
                       "kv_fp16_reread_per_token": {str(c): kv_bytes(c) for c in CONTEXTS}},
       "contracts": CONTRACTS, "measured_point": measured_point, "rows": rows, "required_read_rate": required,
       "contract_A_ceiling_tokens_per_s_at_infinite_rate": round(1e3 / RESIDUAL_MS, 3), "resources": resources}
(HERE / "matrix.json").write_text(json.dumps(out, indent=2) + "\n")
with (HERE / "matrix.csv").open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
with (HERE / "required.csv").open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(required[0])); w.writeheader(); w.writerows(required)
print("rows", len(rows), "check: predicted", round(predicted, 3), "ms vs measured", ITL_MS)
for r in rows:
    if r["read_rate"] in ("2 ports 213 MHz", "4 ports 200 MHz wire ceiling"):
        print(r["contract"], r["read_rate_GB_s"], r["context_tokens"], r["min_ms_per_token"], r["max_tokens_per_s"])
for r in required: print(r)
