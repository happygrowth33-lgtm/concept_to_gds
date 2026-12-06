# KV260 Q8_0 output-head compute: integer block and streaming candidate filter

Two synthesizable Verilog modules for the tied Gemma 3 270M output head
(262,144 rows × 640, Q8_0). `kv_q8_block` is the exact 32-lane integer dot
product requested in the campaign `INTERFACE.md`. `kv_q8_head_tile` streams
weight rows at 16 bytes per cycle and returns the best four rows in fixed
point. The programmable logic does no floating point. The board's float32
logit is not reproduced in hardware: a host certificate decides whether the
best row is provably the board's greedy token, and otherwise the original CPU
head runs.

## Requirements

| ID | Required behavior |
| --- | --- |
| Q8H-1 | One rising-edge clock, active-low synchronous `resetn`. |
| Q8H-2 | `kv_q8_block`: `in_valid`/`in_ready`, `weights[255:0]`, `activations[255:0]`, `out_valid`/`out_ready`, `partials[127:0]`. Byte i is bits `8*i +: 8`, signed. Partial k in bits `32*k +: 32` is the exact sum of `w[i] * x[i]` over lanes with `(i % 8) / 2 == k`, matching the A53 `smull` and `saddlp` fallback. Accepts one block per cycle. Results appear three cycles later, in order, and hold while `out_ready` is low. |
| Q8H-3 | `kv_q8_head_tile` command: a one-cycle `start` while idle latches `rows` and `row_base`, clears the results and raises `busy`. `done` pulses for one cycle after the last row. Results hold until the next `start`. |
| Q8H-4 | Stream: `s_valid`, `s_ready`, `s_data[127:0]`, byte 0 in bits 7:0. First 43 beats: the 680-byte quantized activation row in Q8_0 layout (20 blocks of little-endian float16 scale then 32 int8), then 8 ignored bytes. Then `rows` weight rows of 680 bytes in GGUF order, starting on a beat boundary. The source sends `43 + ceil(rows * 680 / 16)` beats. During the weight phase `s_ready` stays high. |
| Q8H-5 | Row value. A float16 scale with exponent field e and fraction f decodes to mantissa `M = f` and `E = 1` when e is 0, otherwise `M = 1024 + f` and `E = e`; its magnitude is `M * 2^(E - 25)`. For each block, `S` is the exact sum of the 32 products and `P = S * Mw * Mx`, negated when the two scale signs differ. The block term is `floor(P * 2^(Ew + Ex - 10))`. The row value is the sum of its 20 terms as a signed 64-bit integer with LSB 2^-40. |
| Q8H-6 | Best rows. `top_value[k]`, `top_index[k]` and `top_valid[k]` for k = 0..3 hold the four largest row values, largest first. A row is inserted ahead of an entry only when strictly greater, so equal values keep stream order. `top_index` is `row_base` plus the row's position in the stream. |
| Q8H-7 | `flags[0]` is set when a term or a row sum leaves the signed 64-bit range. `flags[1]` is set when a scale has exponent field 31. Either flag invalidates the command. |
| Q8H-8 | Counters. `rows_done` counts completed rows, `beats_in` counts accepted beats, and `checksum` is the sum of every row value modulo 2^64. |
| Q8H-9 | Host certificate (`sw/kv_q8_head.c`). With `M[b]` the largest weight-scale magnitude at block position b over all rows and `x[b]` the activation scale magnitudes, `radius = ceil(2^39 * sum_b M[b] * x[b]) + 20` LSB. The token is accepted only when every tile reports no flags, `rows_done` and `beats_in` equal the expected counts, all expected entries are valid, the tiles together cover every vocabulary row once, and the best value exceeds the second best over all tiles by more than `2 * radius`. Otherwise the caller runs the original CPU head and its greedy rule. |

## Why the certificate holds

The board computes each logit in float32 from 80 lane terms. Each scale
product of two float16 values is exact in float32. Each term has one rounded
multiply and passes through at most ten running additions and three reduction
additions, all round-to-nearest and unfused (confirmed in the board's
`libggml-cpu.so`). The float32 result therefore differs from the exact real
sum by less than `2^-20` times the sum of absolute terms. That sum is at most
`2^19 * sum_b |scale_w[b]| * |scale_x[b]|`, because the four absolute lane
sums of one block total at most `32 * 128^2 = 2^19`. In LSB units this is the
`2^39` term of Q8H-9. The tile forms each block term exactly and floors it
once, which adds less than one LSB per block, 20 in all.

So every row's tile value is within `radius` of its board logit. If the best
value leads the second best by more than `2 * radius`, the best row's board
logit is strictly greater than every other row's, and the lowest-index tie
rule cannot apply. The bound and the acceptance rule follow the campaign's
`certified-bound-interface.md`.

## Verification

| Requirement | Evidence |
| --- | --- |
| Q8H-1, Q8H-2 | `tb/kv_q8_head_tb.v` with `model.py`: 225 blocks including every pairing of -128, 127, 0 and mixed patterns, with input and output stalls. |
| Q8H-3 to Q8H-8 | Same testbench: 11 commands covering 0 to 33 rows, odd row counts, stream stalls, subnormal, zero and negative scales, overflow, Inf and NaN scales, a wrapping `row_base` and equal rows. |
| Q8H-4 to Q8H-8 on real data | `tb/replay_main.cpp` under Verilator with `replay.py` and `check_replay.py`: all 262,144 real weight rows for each of 32 captured head inputs, as two 131,072-row tiles, plus 16 runs with source stalls. Top four, flags, counters and checksum must equal the reference. |
| Q8H-5 reference | `replay.py` checks its vectorised model against the plain-integer `model.tile` on 32 rows per call, including the best eight. |
| Q8H-9 | `replay.py` compares every tile value with the float32 logit that the pinned llama.cpp produced for the same input. `sw/test_head.py` checks the C radius, the certificate and six refusal cases per call. |

`./check.sh /absolute/new-directory MODEL.gguf CAPTURE_DIR` runs all of it.
Set `PYTHON` to an interpreter with numpy. Without the last two arguments it
runs the directed simulation, lint, synthesis and library build only.

## Results

Run on December 6, 2026 with Icarus Verilog 12.0, Verilator 5.046 and
Yosys 0.64 ([tool versions](evidence/tools.txt)).

- Directed simulation passed 225 block products and 11 tile commands over
  4,216 beats. [Log](evidence/sim.log)
- The RTL matched the integer reference on 32 head calls, 8,388,608 real
  rows and 80 tile runs. [Log](evidence/replay.log)
- All 8,388,608 tile values lay within the radius of the llama.cpp float32
  logits. The largest error was 0.20% of the radius. The largest radius was
  0.0039 and the smallest lead over the second-best row was 0.119, which is
  20.4 times the required `2 * radius`. All 32 calls were certified and all
  32 certified tokens equal the board reference tokens.
  [Summary](evidence/replay-summary.json) · [Host test](evidence/host.log)
- One 131,072-row tile took 5,570,614 cycles for 5,570,603 beats. The tile
  adds 11 cycles to the stream.
- Yosys UltraScale+ logic synthesis of one tile: 35 DSP48E2, 3,550 LUTs,
  2,862 flip-flops, 18 RAM32M16 and 32 SRL16E. `kv_q8_block` alone: 32
  DSP48E2. [Cell counts](evidence/synthesis.txt)

## Throughput and bottleneck

The tile consumes one 16-byte beat per cycle, so its rate is the stream rate.
At 200 MHz two tiles on two streams finish the head in 27.85 ms if both
streams deliver 3.2 GB/s without stalls. The measured CPU head takes 46.27 ms
of an 86.43 ms decode forward. Replacing it would give 68.0 ms per token, or
14.7 tokens/s in the decode phase against 11.6. This is a projection. It
excludes DMA setup, cache synchronization, the activation hand-off and the
certificate, and it assumes every token is certified. One stream at 200 MHz
needs 55.7 ms and loses to the CPU. The limit is DDR read bandwidth into the
PL, not arithmetic: one tile uses 3% of the device's DSPs and LUTs.

## Assumptions and gaps

- No Vivado run. Routed timing at 200 MHz is unknown. The longest paths are
  expected in the byte gearbox (a 512-bit buffer with a variable insert
  position), the 64-bit row comparison and the 21 × 22-bit scale multiply.
- No formal properties yet. The stream handshake and the pipeline drain are
  covered by simulation only.
- Exact float32 accumulation in the PL is not implemented. Tokens whose lead
  is inside `2 * radius` cost a full CPU head.
- Activations and reference logits come from the pinned llama.cpp built on an
  Apple M1 with `-march=armv8-a -ffp-contract=off`, the same kernel path as
  the board. The board does not export logits, so board agreement is through
  token IDs. Two prompts, 16 tokens each.
- The certificate covers raw greedy selection only. Any logit processing
  before selection needs the CPU head.
- The host must pass the 680 bytes that `quantize_row_q8_0` writes for the
  head input, and weight rows in GGUF order in DMA-readable memory.
- `checksum` shows that rows were processed. The host cannot recompute it
  without doing the whole head, so it is evidence, not a per-token check.
- Inputs are identified in [inputs.sha256](evidence/inputs.sha256). The
  capture tool and data are in `build/claude-kv260-compute`.
