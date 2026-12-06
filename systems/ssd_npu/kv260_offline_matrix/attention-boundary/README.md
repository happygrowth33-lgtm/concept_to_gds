# Gemma attention query precision on captured tokens

The proposed FP16-query score with FP32 online attention (V1) exceeds the inherited absolute error limit of 1e-5 on real layer-0 inputs. A separate CPU compatibility model (V2) reproduces every bit of the native attention output on the same two prompts. V2 also exceeds the dense64 mathematical reference limit. The distinction matters when selecting an arithmetic contract for accelerator integration.

| Calculation and reference | Max absolute error | RMS error | Components above 1e-5 / 36,864 |
| --- | ---: | ---: | ---: |
| V1 vs dense64 with FP32 Q | 0.02348693 | 0.00085935 | 33,120 |
| V1 vs native CPU Flash Attention | 0.13361359 | 0.00228826 | 33,602 |
| V2 vs native CPU Flash Attention | 0 | 0 | 0 |
| V2 vs dense64 with FP32 Q | 0.12646241 | 0.00244125 | 34,068 |
| FP16 Q vs FP32 Q, both using dense64 | 0.02350005 | 0.00085938 | 33,118 |
| V1 vs dense64 with the same FP16 Q | 0.00002455 | 0.00000056 | 16 |

The short and storage prompts had 6 and 28 prefill tokens. The first greedy output became the input to the following single-token decode. Each position produced one 256-component vector for each of four query heads. The capture includes all 144 head vectors, 1,852 unmasked scores in replay and 36,864 output components. Decode-only maximum absolute errors for V1 vs native CPU were 0.03470612 at position 6 and 0.02977371 at position 28. V2 matched the native decode and prefill outputs bit-for-bit. Per-phase error counts appear in results.json and native-results.json.

## Source and independent calculations

The measured source is native llama.cpp revision `5f7e166cbf7b9ca928c7fad990098ef32358ac75`, armv8-a fallback on Apple arm64. The local Q8_0 GGUF SHA-256 is `e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881`. The CPU callback records the layer-0 Q and K outputs of RoPE, positions, the pre-scaled binary32 input to Flash Attention, the actual binary16 K/V cache and mask, and the native per-head output before its projection. The callback observes both prompt and decode graphs. All padded native cache positions were masked with negative infinity. All included positions were within the 512-token local window and used the causal prefix. Two fresh captures produced identical binary records and generated token IDs.

The independent dense64 reference uses post-RoPE binary32 Q and the actual binary16 KV cache, evaluates the dot and max-shifted softmax in binary64 and weights the cached values in binary64. A second dense64 calculation changes only the query representation. Its score shift reaches 0.00226475 across the 1,852 causal logits.

V1 rounds unscaled Q to binary16. It treats each binary16 coordinate as an exact integer multiple of 2^-24, accumulates all 256 integer products, applies 1/16 and rounds once to binary32 with explicit ties-to-even. It computes stable blockwise softmax and weighted sums in binary32. Results use the specified tile length 32; these short contexts fit a single tile. An eight-token tile also exercised rescaling, with maximum difference of 0.00000763 from tile 32. This is a software test of the two component contracts together.

V2 scales the native query before binary16 conversion, then uses the actual armv8-a four-by-four-lane dot reduction order. The native CPU updates the online maximum and denominator per token, stores the value accumulator in binary16 after rescaling and each multiply-add, and multiplies by the final binary32 reciprocal. The separately authored scalar C model uses explicit FP32 fused multiply-add and the host C math library's expf. It does not link llama.cpp or ggml. The query conversion order changed 43 components at the binary16 subnormal boundary across both prefills. The float32 bits of every V2 output matched the recorded native output. A different CPU implementation or math library needs its own native comparison.

## Real decode score RTL

The frozen P=8 score unit at Git commit `4ff778066023c2f6863b1386cb514951716f0f81` ran in Icarus on both captured decode queries and all 7 and 29 causal keys. All four heads matched the integer/single-RNE oracle for each key. The default raw-dot configuration returned 144 correct binary32 words, and a separate run with SCALE_SHIFT=4 returned all 144 Gemma-scaled score words. Source starvation and output backpressure occurred in both cases. The short prompt produced 253 source-gap and seven sink-stall cycles, and the storage prompt produced 965 and 31 respectively.

Software consumed the observed RTL handshakes, applied the exact 1/16 factor to the raw-dot configuration and evaluated FP32 online softmax/V. All 2,048 decode output components agreed bit-for-bit with V1 for each hardware configuration, including its recorded accuracy failures. The software stage and V2 have no hardware implementation in this experiment.

## Replay

With Python, NumPy and a C compiler supporting `_Float16`, the saved fixtures replay without the model or llama.cpp.

```sh
python3 verify.py
python3 check_native.py
python3 rtl-check/check.py
```

The native capture can be regenerated with Apple arm64 and the prebuilt static libraries for the pinned CPU runtime. Each binary fixture preserves logical tensor order after honoring ggml's byte strides. Its records contain a 32-byte ASCII tag, five little-endian int32 fields (graph, source ggml type, three extents in fastest-first order) and values widened to binary32. Original binary16 operands are exactly representable in this storage.

```sh
MODEL_PATH=/absolute/path/to/model.gguf LLAMA_SRC=/absolute/path/to/llama.cpp LLAMA_LIB_BUILD=/absolute/path/to/build bash capture.sh
```

The exported *-decode-q.f32 and *-decode-k.f32 files use the format of the separate score testbench's real-input option. Together they contain the 4 × 256 post-RoPE query and the causal cache's 7 or 29 × 256 keys. The score replay requires Icarus and the pinned source commit in the Git object store. This study ends before the output projection. Larger or sliding-window-boundary contexts, integrated RTL attention, later layers, accelerator feedback into decoding and token throughput remain open.
