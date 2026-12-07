"""Summarize matched application timings and disjoint PFL submission components."""
import json
import statistics
import sys
from pathlib import Path

PROMPTS = ("short", "storage")
ROUNDS = (1, 2, 3)
ARMS = ("head", "prefill")
median = statistics.median


def check(condition, message):
    if not condition:
        raise ValueError(message)


def breakdown(launch):
    total = launch["submit_ns"]
    ioctl = launch["ioctl_ns"]
    kernel = launch["kernel_ns"]
    device = launch["device_ns"]
    read = launch["return_ns"]
    packing = launch["pack_ns"]
    stage = launch["stage_ns"]
    # kernel includes allocation, register snapshots and user copy. read time
    # includes stats register reads and AXI-Lite readback; both are post-command.
    components = {
        "stage": stage, "pack": packing, "device": device, "readback": read,
        "other_kernel": kernel-device-read, "ioctl_outside_kernel": ioctl-kernel,
        "other_submit": total-ioctl-stage-packing, "activation_quantization": launch["quant_ns"],
        "q40_to_float": launch["convert_ns"]
    }
    check(all(v >= 0 for v in components.values()), "negative timing residual")
    check(launch["audit_ns"] == 0 and launch["checked"] == 0, "audited measurement in timing set")
    return components


def summarize(records):
    pairs = {}
    for r in records:
        if r["verified"] or r["prompt"] not in PROMPTS or r["round"] not in ROUNDS:
            continue
        key = (r["round"],r["prompt"],r["arm"])
        check(key not in pairs, f"duplicate timing record {key}")
        pairs[key] = r
    check(set(pairs) == {(i,p,a) for i in ROUNDS for p in PROMPTS for a in ARMS},
          "incomplete timed pair set")
    rounds = []
    for rnd in ROUNDS:
        combined = {a: 0 for a in ARMS}
        by_prompt = {}
        for name in PROMPTS:
            base, test = [pairs[rnd,name,a] for a in ARMS]
            check(all(base[k] == test[k] for k in ("prompt_ids","output_ids","delivered_hex")),
                  "unequal prompt or output")
            check(len(base["output_ids"]) == 16, "expected 16 output IDs")
            costs = [breakdown(x) for x in test["pfl_launch"]]
            for r in (base,test):
                combined[r["arm"]] += r["elapsed_s"]
            by_prompt[name] = {
                "first_arm": min((base,test),key=lambda r:r["started_at"])["arm"],
                "head_elapsed_ms": base["elapsed_s"]*1000,
                "combined_elapsed_ms": test["elapsed_s"]*1000,
                "combined_minus_head_ms": {
                    "prefill": (test["prefill_s"]-base["prefill_s"])*1000,
                    "ttft": (test["ttft_s"]-base["ttft_s"])*1000,
                    "post_ttft": ((test["elapsed_s"]-test["ttft_s"])-
                                  (base["elapsed_s"]-base["ttft_s"]))*1000,
                    "elapsed": (test["elapsed_s"]-base["elapsed_s"])*1000,
                },
                "pfl_commands": len(costs),
                "pfl_component_ms": {k:sum(x[k] for x in costs)/1e6 for k in costs[0]},
                "equal_head_fallback": all(base["head_decision"][p]["fallback"] ==
                                           test["head_decision"][p]["fallback"]
                                           for p in ("warmup","prefill","decode")),
            }
        rates = {k:32/v for k,v in combined.items()}
        rounds.append({"round":rnd,"per_prompt":by_prompt,"two_request_rates":rates,
                       "paired_rate_gain_pct":100*(rates["prefill"]/rates["head"]-1)})
    per_arm = {a:median([r["two_request_rates"][a] for r in rounds]) for a in ARMS}
    gains=[r["paired_rate_gain_pct"] for r in rounds]
    return {"rounds":rounds,"median_two_request_tokens_s":per_arm,
            "ratio_of_median_rate_gain_pct":100*(per_arm["prefill"]/per_arm["head"]-1),
            "paired_gain_pct":{"min":min(gains),"median":median(gains),"max":max(gains)}}

if __name__ == "__main__":
    data = Path(sys.argv[1]).read_text().splitlines()
    print(json.dumps(summarize(list(map(json.loads,data))), indent=2))
