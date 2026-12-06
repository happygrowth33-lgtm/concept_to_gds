"""Check the shadow run and write results.json. See spec.md."""
import json
from pathlib import Path

here = Path(__file__).resolve().parent
raw = json.loads((here / "raw.json").read_text())
build = here.parents[2]
projections = json.loads((here.parent / "projections" / "results.json").read_text())
local_reference = {name: json.loads((build / "claude-kv260-compute" / "capture-data" / f"{name}.json").read_text())
                   for name in ("short", "storage")}
EXPECTED_CALLS = {"blk.0.ffn_gate.weight": 2048, "blk.0.ffn_up.weight": 2048, "blk.0.attn_q.weight": 1024,
                  "blk.0.attn_k.weight": 256, "blk.0.attn_v.weight": 256}

summary = {"scope": "local CPU runtime, layer 0, decode graphs only, two prompts x 16 tokens; no board, timing or "
                    "token-rate claim", "prompts": {}}
for name, modes in raw.items():
    base = modes["baseline"]
    assert len(base["output_ids"]) == 16 and len(base["steps"]) == 16
    assert base["tokens_equal_baseline"] and all(s["logits_changed"] == 0 for s in base["steps"])
    entry = {"prompt_ids": base["prompt_ids"], "baseline_output_ids": base["output_ids"],
             "baseline_min_top_margin": min(s["margin"] for s in base["steps"]),
             "baseline_equals_earlier_local_capture": base["output_ids"] == local_reference[name]["output_ids"]
             and base["prompt_ids"] == local_reference[name]["prompt_ids"], "modes": {}}
    control = modes.pop("control_zero_gate_and_q")
    # The control overwrites the same buffers with zeros: the first decode step must change.
    assert control["steps"][0]["logits_changed"] == 0 and control["steps"][1]["logits_changed"] > 200000
    entry["control_overwrite_reaches_logits"] = {"step_1_logits_changed": control["steps"][1]["logits_changed"],
                                                 "step_1_max_abs_logit_difference": control["steps"][1]["max_abs_logit_difference"]}
    for mode, data in modes.items():
        # SH-3 and SH-7: every node group saw the 15 decode graphs and the right row counts.
        for weight, rows in EXPECTED_CALLS.items():
            group = data["node_difference_from_cpu"][weight]
            assert group["calls"] == len(data["steps"]) - 1 and group["values"] == group["calls"] * rows, (mode, weight)
        assert data["steps"][0]["logits_changed"] == 0          # prompt graph is never modified
        compared = [s for s in data["steps"] if s["comparable"]]
        entry["modes"][mode] = {
            "output_ids": data["output_ids"], "tokens_equal_baseline": data["tokens_equal_baseline"],
            "first_different_step": data["first_different_step"],
            "steps_compared": len(compared),
            "top_token_equal_on_compared_steps": all(s["top"] == b["top"] for s, b in zip(data["steps"], base["steps"])
                                                     if s["comparable"]),
            "max_abs_logit_difference": max(s["max_abs_logit_difference"] for s in compared),
            "logits_changed": sum(s["logits_changed"] for s in compared),
            "logits_compared": 262144 * len(compared),
            "min_top_margin": min(s["margin"] for s in data["steps"]),
            "largest_margin_change": max(abs(s["margin"] - b["margin"]) for s, b in zip(data["steps"], base["steps"])
                                         if s["comparable"]),
            "first_step_with_changed_logits": next((s["step"] for s in compared if s["logits_changed"]), -1),
            "next_quantized_input": data["next_quantized_input"],
            "node_difference_from_cpu": data["node_difference_from_cpu"]}
    summary["prompts"][name] = entry

# SH-8: the shadow reproduces the RTL study's differences on the short prompt's first decode graph.
first = raw["short"]["baseline"]["first_decode_graph"]
rtl = {g: v for case in projections["cases"] if case["case"] in ("ffn", "qkv") for g, v in case["groups"].items()}
names = {"gate": "blk.0.ffn_gate.weight", "up": "blk.0.ffn_up.weight", "q": "blk.0.attn_q.weight",
         "k": "blk.0.attn_k.weight", "v": "blk.0.attn_v.weight"}
summary["shadow_equals_rtl_study"] = {}
for short_name, weight in names.items():
    if short_name not in rtl:
        continue
    same = (first[weight]["float32_bit_equal"] == rtl[short_name]["float32_bit_equal"]
            and abs(first[weight]["max_abs_difference_before_float32_rounding"]
                    - rtl[short_name]["max_absolute_cpu_error"]) < 1e-15)
    summary["shadow_equals_rtl_study"][short_name] = {
        "shadow_bit_equal": first[weight]["float32_bit_equal"], "rtl_bit_equal": rtl[short_name]["float32_bit_equal"],
        "shadow_max_abs": first[weight]["max_abs_difference_before_float32_rounding"], "rtl_max_abs": rtl[short_name]["max_absolute_cpu_error"],
        "agree": same}
assert len(summary["shadow_equals_rtl_study"]) == 5 and all(v["agree"] for v in summary["shadow_equals_rtl_study"].values())
assert projections["prompt_and_greedy_tokens"]["output_ids"] == raw["short"]["baseline"]["output_ids"][:2]

summary["substitution_executed"] = True
summary["all_modes_tokens_equal_baseline"] = all(m["tokens_equal_baseline"] for p in summary["prompts"].values()
                                                 for m in p["modes"].values())
(here / "results.json").write_text(json.dumps(summary, indent=1) + "\n")
for name, entry in summary["prompts"].items():
    for mode, m in entry["modes"].items():
        print(name, mode, "tokens_equal", m["tokens_equal_baseline"], "first_diff", m["first_different_step"],
              "max_logit_diff %.3g" % m["max_abs_logit_difference"], "changed", m["logits_changed"], "/", m["logits_compared"],
              "first_changed_step", m["first_step_with_changed_logits"], "min_margin %.6g" % m["min_top_margin"], "margin_change %.3g" % m["largest_margin_change"])
    print(name, "control:", entry["control_overwrite_reaches_logits"])
    for mode in ("ffn", "qkv"):
        print(name, mode, entry["modes"][mode]["next_quantized_input"])
    print(name, "baseline equals earlier local capture:", entry["baseline_equals_earlier_local_capture"])
print("shadow vs RTL study:", {k: v["agree"] for k, v in summary["shadow_equals_rtl_study"].items()})
print("PASS: substitution executed; checks hold" if summary["all_modes_tokens_equal_baseline"]
      else "CHECKS HOLD; TOKENS DIFFER in at least one mode")
