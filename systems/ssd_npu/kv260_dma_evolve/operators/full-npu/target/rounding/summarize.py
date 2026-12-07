#!/usr/bin/env python3
"""Sum the compared words of one exact_board receipt without double counting.

RoPE and the attention denominator are replayed once per candidate on the same
nodes, so exactly one candidate of each is selected. The empty ROPE and
FLASH_ATTN_EXT placeholder rows and every other candidate are left out.
Usage: summarize.py RECEIPT.json ROPE_CANDIDATE DENOMINATOR_CANDIDATE
"""
import hashlib
import json
import sys

path, rope, den = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
raw = open(path, "rb").read()
doc = json.loads(raw)
out = {"receipt": path.rsplit("/", 1)[-1], "receipt_sha256": hashlib.sha256(raw).hexdigest(),
       "token_limit": doc["token_limit"], "rope_candidate": rope, "denominator_candidate": den, "prompts": {}}
for name, run in doc["prompts"].items():
    ops = run["operators"]
    for parent in ("ROPE", "FLASH_ATTN_EXT"):
        assert ops[parent]["nodes"] == 0 and ops[parent]["values"] == 0, parent
    chosen = {"ROPE.candidate_%d" % rope, "FLASH_ATTN_EXT.denominator_candidate_%d" % den}
    selected = {k: v for k, v in ops.items()
                if k in chosen or ("candidate_" not in k and k not in ("ROPE", "FLASH_ATTN_EXT"))}
    rejected = {k: {"values": v["values"], "bit_mismatches": v["bit_mismatches"]}
                for k, v in ops.items() if "candidate_" in k and k not in chosen}
    out["prompts"][name] = {
        "prompt_tokens": run["prompt_tokens"],
        "output_tokens": run["output_tokens"],
        "selected_operator_rows": sorted(selected),
        "selected_nodes": sum(v["nodes"] for v in selected.values()),
        "selected_words": sum(v["values"] for v in selected.values()),
        "selected_bit_mismatches": sum(v["bit_mismatches"] for v in selected.values()),
        "selected_nodes_not_checked": {k: v["nodes_not_checked"] for k, v in selected.items() if v["nodes_not_checked"]},
        "not_modelled_nodes": run["not_modelled_nodes"],
        "rejected_candidates": rejected,
    }
json.dump(out, sys.stdout, indent=2, sort_keys=True)
print()
