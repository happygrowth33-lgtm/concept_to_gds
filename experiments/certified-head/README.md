# Certified greedy selection for a Q8 Gemma head

A Q40 head tile can return a token ID when the best approximate row beats every rival by a proven margin. The CPU needs the global two highest distinct row scores from all tiles, the original 20 activation scales, and 20 immutable maxima from the weights. If the scores are too close or transport validation fails, it runs its full original greedy head, including its lowest-ID tie behavior.

On the pinned Gemma 3 270M Q8_0, both integer examples enclosed **8,388,608 of 8,388,608** captured FP32 logits and certified **32 of 32** expected IDs from two prompts. The smallest lower-bound lead was 0.11437652 for Q40 and 0.11499895 for Q32. The source activations and native FP32 logits were captured with the frozen nonfused ARM path on Apple M1; the greedy sequences matched the recorded KV260 references. The original comparison includes one prefill selection and 15 decode selections per prompt. These are numeric replay results. They do not measure on-board speed.

## Integrate the Q40 gate

1. Authenticate the weight buffer against the pinned GGUF and ensure the CPU and PL consume identical little-endian Q8_0 blocks for the same token. Compute the 20 weight half-scale maxima over all 262,144 rows at model preparation; their expected binary16 bit patterns are in measured.json.
2. Complete and validate all transport descriptors, disjoint range coverage, flags, activation generation, byte/row counts, and the exact raw greedy sampler mode. Merge the first two actual distinct indices by signed score over every tile. The tile's existing top-four output supplies both when enough rows are present. Handle small partitions and ties when merging. Keep the complete CPU head available.
3. Call q40_head_winner in q40_gate.c with those values. It uses integer arithmetic, checks scale range and demands a strict gap. On false, recompute the full CPU head. The caller owns buffer/data integrity and row membership; row count alone cannot establish either. Pipelines with logit modification, penalties, softcapping that introduces ties, or stochastic sampling need their own end-to-end contract.

The helper was compiled and tested against all 32 recorded global top pairs. Independent RTL simulation fed four real rows per invocation (global first and second from the reference, plus two other rows) over a 128-bit stream into Claude's tile. All 128 reported indices and Q40 scores matched the independent model. The RTL hashes and scope appear in slice-evidence.json. Full-vocabulary replay used the numeric model. Each RTL slice has four local indices; it does not exercise a full DDR command or prove FPGA timing.

## Derivation

Let s[b] be the product of the two original binary16 scales, D[b,l] one of the four exact integer Arm lane sums, and S the exact real dot. Every finite half product is exact in binary32: it has at most 22 significant bits and the minimum nonzero product is 2^-48. The integer sums fit binary32 exactly. For signed 8-bit inputs the sum over lanes of |D[b,l]| is bounded by 32 × 128² = 2^19.

The frozen Arm path has one rounded multiply on a term's path, at most ten separate running additions, and three final reductions. Unit roundoff u=2^-24 under RN-even yields absolute error at most gamma(14) times the sum of absolute scaled terms, where gamma(14)=14u/(1−14u)<2^-20. This follows by expanding the products of the per-operation factors (1+delta), with |delta|≤u; cancellation does not enter the denominator. Finite intermediate sums are multiples of 2^-48 and are far from FP32 underflow. For the explicit accepted range |s|≤2^-6 and 20 blocks, overflow is impossible in the reference. Alternative FP contraction, grouping, rounding or quantization needs a fresh bound.

**Q40, compatible with the observed tile.** One row computes the sum of floor(2^40 s[b] Σ_l D[b,l]). Twenty independently floored terms differ from the exact dot scaled to Q40 by less than 20 units. For weight-column maxima M[b] and the original activation half scales d[b], a uniform per-token error radius in integer Q40 units is

    E = ceil(2^39 × sum_b(M[b] × |d[b]|)) + 20

The host helper multiplies half mantissas and aligns them in units of 2^-48, then rounds upward exactly. Unsupported scales force full fallback. Two distinct globally ordered scores p1 and p2 certify a unique best when p1−p2 > 2E. The integer comparisons avoid overflow. Equality forces fallback. No weight scan per output token is necessary after authenticating and precomputing the maxima.

**Q32, alternative row-local version.** Set t[b]=round-even(2^32 s[b]), P=Σ_b t[b] Σ_l D[b,l], A=Σ_b|t[b]|. Rounding 20 scale values adds at most 20 × 2^19/2 = 5,242,880 units of Q32 error. Arm floating-point error adds at most ceil((A+10)/2) units by the bound above. Track the greatest lower endpoint P−E and the two greatest upper endpoints P+E with distinct row IDs. A row wins only if its lower bound exceeds the largest upper bound among its rivals. Under the stated scale range, each t fits signed 28 bits, the block dot fits signed 21 bits, and P fits signed 52 bits. Check the range and all stream/fault guards. Q32 would require a row-reducer change in the tile.

The pinned llama.cpp Gemma3 graph at 5f7e166cbf7b9ca928c7fad990098ef32358ac75 assigns the final build_lora_mm(model.output, cur) directly to result_output and t_logits (src/llama-model.cpp, lines 10812–10815). The board client uses greedy sampling and the pinned model with no LoRA. Other graph families and adapters require fresh validation.

## Resource and throughput interpretation

The Q40 certificate reuses the proposed Q40 tile's reported scores. Twenty small integer scale calculations, a global top-two merge and one comparison execute on the host per head invocation. This version adds no new PL arithmetic or extra DDR pass in the certified path. A software fallback reads the full head again and can increase tail latency. A tile consuming 16 bytes per cycle must spend at least 42.5 cycles per 680-byte row in steady state, plus per-command activation input, startup, stalls, finish and transport overhead. This is a bandwidth lower bound, conditional on meeting timing and supplying the data. The Q32 alternative could pipeline one signed scale×dot and two integer accumulators per block; its II, DSP usage, frequency and power require synthesis and routing. This experiment used host simulation and did not run FPGA synthesis, placement, routing or the board.

## Reproduce

Python 3.8 or newer with NumPy, a C compiler, and the GGUF matching SHA-256 e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881 suffice for offline reference tests. The small q8-cases.json file stores the 32 quantized activation vectors and SHA-256 of every native FP32 logits vector. Portable replay reconstructs the four-lane reference in original reduction order and checks all 32 digests against the original capture. No network or supplier inference call is required after obtaining the model.

    python3 adversarial.py
    python3 check_host.py
    python3 portable.py /path/to/model.gguf

For an independent run against original binary captures, or a tile check with Icarus and the matching RTL files, use

    python3 replay.py /path/to/model.gguf /path/to/capture-data fresh.json
    python3 check_tile.py /path/to/model.gguf /path/to/kv_q8_head/rtl

The adversarial suite includes an exact nonzero tie, all-zero tie, a positive winner whose margin is 2^-48, invalid scale range, signed extrema, nonfinite scales, incomplete/gapped row ranges, multiple overlapping rivals and 60 seeded randomized six-row heads. On ambiguous finite inputs it verifies the full Arm reference fallback's greedy ID.
