# Exact replay: every operator of the decode graph, bit for bit

Run locally on December 8, 2026. No board, no Vivado. `exact.cpp` visits every
node of the pinned llama.cpp graph (5f7e166c, armv8-a, no FMA contraction,
4 threads, Apple M1), recomputes its output with scalar arithmetic that
hardware can implement, and compares all 32 bits. Nothing is overwritten.

## Result

**0 mismatches in 210,182,144 compared values.** Two prompts, 16 and 128
output tokens, prompt processing included. Every arithmetic operator of the
graph is covered, so a PL data path that follows these recipes keeps exact
scores. That is contract C in `../spec.md`: the campaign's exact-score rule
would hold without a token-identity exception.

| Run | Output tokens | Values compared | Bit mismatches |
| --- | ---: | ---: | ---: |
| short, 16 | 16 | 12,213,888 | 0 |
| storage, 16 | 16 | 20,394,368 | 0 |
| short, 128 | 128 | 84,696,704 | 0 |
| storage, 128 | 128 | 92,877,184 | 0 |

## Recipe per operator

| Operator | Nodes per token | Exact arithmetic |
| --- | ---: | --- |
| Q8_0 product (Q, K, V, output, gate, up, down, head) | 127 | Activation per 32 values: max abs, `d = amax / 127`, `id = 1 / d`, round to nearest even. Per block four int32 lane sums (lane = bytes 2l, 2l+1 of each 8). `scale = f32(d_w) × f32(d_x)`. `acc[block & 1][lane] += float(sum) × scale`, multiply then add. Row = `((a0+a1)+(a2+a3))` even, same odd, then even + odd. Holds for 640, 1,024 and 2,048 inputs and for multi-column prompts. |
| RMS norm | 109 | `sq = x × x` in float32, running sum in float64 in index order, `mean = float32(sum / n)`, `scale = 1 / sqrt(mean + eps)`, `y = x × scale`. |
| Norm weight multiply, residual add, scale | 164 | Element-wise float32. |
| GEGLU | 18 | `x ≤ −10` gives 0. `x ≥ 10` gives `x × g`. Otherwise convert `x` to FP16, read a 65,536-entry FP16 table, convert to float32, multiply by `g`. |
| RoPE | 36 | Cosine and sine per position from a table. Output = `x0·c − x1·s`, `x0·s + x1·c`, four multiplies, not fused. |
| Attention | 18 | Query to FP16. Per key: float32 fused multiply-add into four 4-lane accumulators (element `16b + 4j + l`), reduce `(s0+s2)+(s1+s3)` per lane then `(r0+r1)+(r2+r3)`, times scale, plus mask. Running maximum `M`: on a new maximum multiply the FP16 value accumulator by `expf(M_old − M)`, else weight `expf(s − M)`. Accumulator = `fp16(fma(v, weight, acc))`. `S = S × ms + vs`. Output = `f32(acc) × (1 / S)`. |
| Embedding row | 1 | `float(int8) × f32(scale)`. |

Hardware primitives needed: float32 add, multiply, divide, square root and
fused multiply-add, one float64 add and divide, int-to-float, float32 and FP16
conversion, a 65,536 × 16-bit ROM, a cosine/sine table, and `expf`.

## What is still open

- **`expf`, the GELU table and the cosine/sine values come from the C library.**
  This check ran both sides on the same macOS library, so it proves the
  operator order, not the library values. On the board the table and the
  cosine/sine values can be dumped from the runtime and loaded as data.
  `expf` must reproduce the board's glibc routine bit for bit, or the host
  must supply it. Attention calls it once per key per head: 72 × context
  per token. A recipe and an exhaustive local sweep are in `../expf/README.md`.
  It still needs one CPU-only run on the board (`../expf/board_probe.c`).
- The float64 running sum in RMS norm and the float32 accumulators in the
  product kernel are sequential. Their adder latency sets a minimum time per
  element that is not in the roofline.
- Not in this check: key/value FP16 store (`SET_ROWS`) and the mask copy,
  which are conversions, and 2 integer `GET_ROWS` nodes per graph.
- Two prompts. The recipes are structural, but other shapes (context above
  128 tokens, window masking in local layers beyond 512) were not exercised.
- No RTL, no resource or timing estimate for these float operators.

## Files

`exact.cpp`, `run.sh` (arguments are token counts), `raw-16.json`,
`raw-128.json`, `summary.json`, `inputs.sha256`.

Reproduce: `./run.sh 16 128`
