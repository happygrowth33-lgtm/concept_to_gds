"""Capture real Gemma decode activations for the four-lane DMA replay."""
import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
from unittest.mock import patch

import mlx.core as mx
from mlx_lm import load
from mlx_lm.models import gemma3_text
import numpy as np


PROMPTS = (
    "Storage teams need",
    "The controller keeps a snapshot for each request.",
    "An inference request waits for its key and value pages before it starts computing attention.",
)
LAYERS = (0, 5, 17)
HEAD = 0
LANES = 4
WINDOW = 16


def quantize(value, maximum):
    floats = np.array(value.astype(mx.float32))
    if not np.isfinite(floats).all():
        raise ValueError("non-finite attention activation")
    scale = float(np.max(np.abs(floats))) / maximum or 1.0
    return np.rint(floats / scale).clip(-maximum, maximum).astype(np.int32).tolist(), scale


def capture(checkpoint):
    model, tokenizer = load(checkpoint)
    if (len(model.layers), model.args.head_dim) != (18, 256):
        raise ValueError("expected the Gemma 3 270M architecture")
    attention = gemma3_text.scaled_dot_product_attention
    cases, generations = [], []
    captured = []
    calls = 0

    def observe(queries, keys, values, *args, **kwargs):
        nonlocal calls
        layer = calls
        calls += 1
        if layer in LAYERS:
            captured.append((layer, queries[0, HEAD, -1, :LANES],
                             keys[0, 0, -WINDOW:, :LANES], values[0, 0, -WINDOW:, :LANES]))
        return attention(queries, keys, values, *args, **kwargs)

    with patch.object(gemma3_text, "scaled_dot_product_attention", observe):
        for prompt in PROMPTS:
            token_ids = tokenizer.encode(prompt)
            tokens = token_ids
            cache = model.make_cache()
            generated = []
            for step in range(4):
                calls = 0
                captured.clear()
                next_token = mx.argmax(model(mx.array([tokens]), cache=cache)[0, -1])
                token = next_token.item()
                if tuple(layer for layer, *_ in captured) != LAYERS:
                    raise RuntimeError("expected Gemma layers did not produce attention activations")
                generated.append(token)
                tokens = [token]
                for layer, query_float, keys_float, values_float in captured:
                    query, q_scale = quantize(query_float, 7)
                    keys, k_scale = quantize(keys_float, 7)
                    values, v_scale = quantize(values_float, 127)
                    entries = [(True, key, value) for key, value in zip(keys, values, strict=True)]
                    visible = len(entries)
                    entries.extend([(False, [0] * LANES, [0] * LANES)] * (-visible % 4))
                    cases.append({"prompt_index": len(generations), "decode_step": step, "layer": layer,
                                  "visible_tokens": visible, "query": query,
                                  "quantization_scales": {"query": q_scale, "key": k_scale, "value": v_scale},
                                  "pages": [entries[i:i + 4] for i in range(0, len(entries), 4)]})
            generations.append({"prompt": prompt, "prompt_token_ids": token_ids,
                                "generated_token_ids": generated, "continuation": tokenizer.decode(generated)})

    weights = {}
    for path in sorted(checkpoint.glob("*.safetensors")):
        with path.open("rb") as stream:
            weights[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"checkpoint_revision": checkpoint.name, "weight_sha256": weights,
            "versions": {name: version(name) for name in ("mlx", "mlx-lm", "numpy", "transformers")},
            "query_head": HEAD, "kv_head": 0, "lane_count": LANES, "head_dimension": model.args.head_dim,
            "generations": generations, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = capture(args.checkpoint)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(f"Captured {len(report['cases'])} slices from {len(report['generations'])} Gemma continuations")


if __name__ == "__main__":
    main()
