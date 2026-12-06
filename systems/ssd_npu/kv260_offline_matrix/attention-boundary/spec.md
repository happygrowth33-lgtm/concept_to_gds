# Gemma query precision at the attention boundary

Use the archived Gemma 3 270M Q8_0 GGUF, frozen short and storage prompts, and pinned CPU llama.cpp backend. Capture layer 0 post-RoPE query and key, actual flash attention operands and per-head output for every prompt token and the first single-token decode for each prompt. The scope ends before the output projection.

- AB-01. Confirm four query heads, one shared KV head, width 256, native FP16 cache, position indices, causal mask, finite inputs and zero bias. Verify binary32 pre-scaling by 1/16 against unscaled post-RoPE Q and verify the rounded post-RoPE K equals stored K.
- AB-02. For the model with binary32 Q and binary16 KV, compute dense stable attention in binary64. Independently round Q to binary16, accumulate all 256 products exactly, round the scaled score once to binary32, and apply stable online softmax and FP32 value accumulation. Compare full 256-component head outputs to the binary64 calculation and directly to the native CPU output.
- AB-03. Report maximum and RMS absolute errors, per-element counts above the inherited absolute 1e-5 attention-model tolerance, and separate errors attributable to the Q representation and online rounding. Preserve outcomes even if the existing tolerance fails. Reuse the native mask; both prompts fit the 512-position sliding window.
- AB-04. Save a reproducible compact fixture below 3 MiB. This CPU numeric experiment exercises captured operator inputs and outputs. It excludes clock cycles, FPGA measurements, token-rate and integrated attention RTL.

AB-05. Preserve the FP16-query exact-score/FP32-value design as V1. Evaluate a separate native-compatibility CPU model V2 against the captured native CPU and against the original dense64 reference. Both retain the same absolute 1e-5 bound. Check bit-level agreement on the pinned host and report the first differing component if any.

AB-01 and AB-04 passed. AB-02 and AB-03 established V1's numerical gaps against the original dense64 and native references; the 1e-5 limit failed for both. AB-05 passed for native bit identity on both prompts and failed for dense64 agreement. No acceptance threshold changed. See results.json and native-results.json for per-phase counts.

AB-06. Stream both captured decode queries and all 7 and 29 causal cache keys through the frozen P=8 score RTL. Verify four binary32 scores per key, flags and stalls. Check the raw compiled default and Gemma-scaled parameter separately. Feed only the observed hardware score words into the software online stage and compare that boundary with V1.

AB-06 passed for all 144 distinct decode scores in each of two hardware scale configurations, including source and sink stalls. The subsequent FP32 online software stage reproduced V1's previously recorded output errors.
