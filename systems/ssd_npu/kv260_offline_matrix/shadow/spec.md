# Software shadow of fixed-point layer-0 projections inside llama.cpp

Offline qualification, December 6, 2026. No board, no Vivado. Question: if
the layer-0 FFN gate and up products and the layer-0 Q, K and V products of
Gemma 3 270M Q8_0 were replaced at decode by the RTL's fixed-point values,
would the model's greedy output change?

## Method

The pinned llama.cpp runs on the local CPU with an evaluation callback. For
each selected `MUL_MAT` node the runtime first computes its normal float32
result. The callback then recomputes the result with the fixed-point
definition below from the node's own float32 input and the GGUF weight bytes,
and overwrites the node's output buffer before any later node reads it. The
rest of the graph is the unchanged CPU runtime.

## Requirements

| ID | Requirement |
| --- | --- |
| SH-1 | Model: the archived GGUF (SHA-256 e00cf795…4881). Runtime: the pinned llama.cpp libraries built for `armv8-a` without fused multiply-add, linked read-only from `build/claude-kv260-compute/llama-build`. Context 256, four threads, greedy sampling, 16 output tokens. |
| SH-2 | Prompts: `short` and `storage` from `gemma_board/prompts.json`, unchanged. |
| SH-3 | Substituted nodes: `MUL_MAT` with weight `blk.0.ffn_gate.weight`, `blk.0.ffn_up.weight`, `blk.0.attn_q.weight`, `blk.0.attn_k.weight` or `blk.0.attn_v.weight`, in single-token decode graphs only. The prompt graph is never modified. |
| SH-4 | Shadow arithmetic. Quantize the 640-value input as llama.cpp does per 32 values: `d = amax / 127`, `q = round-half-even(x * (1 / d))`, scale stored as float16. For each weight row, `value = sum over 20 blocks of floor(S * Mw * Mx * 2^(Ew + Ex - 10))`, signed, sign from the two scale signs, with S the exact sum of 32 int8 products and float16 decoded as `M * 2^(E - 25)`. This is the definition verified in RTL in `designs/kv_q8_head` and `../projections`. The injected float32 is `float(double(value) * 2^-40)`. |
| SH-5 | Modes, each a fresh context in one process: `baseline` (callback observes the same nodes and changes nothing), `ffn` (gate and up), `qkv`, and `all`. Each mode decodes freely from its own tokens. |
| SH-6 | Per mode and prompt, record output token IDs, first step that differs from baseline, and per step: top token, top-two logit margin, largest absolute logit difference from baseline and the number of logits whose bits differ. Step-wise logit comparisons are valid only while the token histories agree. |
| SH-7 | Per substituted node group, record calls, values, values whose float32 bits equal the CPU result, and largest absolute difference. |
| SH-8 | Shadow validity: on the short prompt's first decode graph, the gate and up differences must equal those the RTL study recorded in `../projections/results.json`. |
| SH-10 | Control. A fifth mode overwrites the gate and Q results with zeros at the same point. It is not a shadow. The logits of the first decode step must change, which proves that an overwrite at these nodes reaches the output. |
| SH-11 | Absorption evidence. At the next nodes that requantize their input to Q8_0 (`blk.0.ffn_down.weight` and `blk.0.attn_output.weight`), record per decode graph whether the float32 input and its quantized bytes differ from baseline. |
| SH-9 | Fallback. If a mode cannot substitute the nodes, say so and report single-layer propagated error from the original tensors instead. |

## Scope and separations

- Acceptance definitions are unchanged. This run decides nothing about board
  acceptance.
- The baseline is the local CPU runtime. Agreement of that runtime with the
  board's PS output is a separate check, reported separately through token
  IDs only.
- Substitution covers decode steps of layer 0 only. Seventeen other layers,
  the prompt graph and the output head are original.
- Two prompts, 16 tokens each. No statement about other prompts.
- No timing, token rate or board claim follows from this run.
