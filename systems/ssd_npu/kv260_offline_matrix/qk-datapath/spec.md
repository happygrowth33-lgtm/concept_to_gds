# qk_score_unit — shared-K attention score (QK) datapath

Status: **draft, RTL written, nothing executed yet** (see section 9).

## 1. Scope

`qk_score_unit` computes the raw attention scores of one decode step for a
grouped-query attention block with one shared key head:

    score[h] = sum_{i=0}^{D-1} Q[h][i] * K[i]        h = 0..H-1

One K vector (D = 256 coordinates) is streamed **once** and multiplied
against H = 4 stored Q head vectors in parallel.

In scope: Q load, K stream, dot product, conversion to binary32, framed
ready/valid interfaces.

Out of scope (owned elsewhere or not built): Q/K RMS norm, RoPE, attention
mask, softmax (online-softmax agent), V weighting, output projection, KV
cache address generation (address-matrix agent), DMA/AXI shells, CDC.
**This is QK only, not complete attention.** No result from this directory
may be reported as an attention, layer, or token/s figure.

## 2. Assumptions and open questions

| ID | Assumption | Verified here? |
|----|------------|----------------|
| A1 | Gemma 3 270M attention: 4 query heads, 1 KV head, head_dim 256 | No (no network/model in this cwd; taken from the task statement) |
| A2 | Attention scaling is `query_pre_attn_scalar^-0.5 = 2^-4`, an exact power of two | No. Exposed as `SCALE_SHIFT`; default 0 (raw dot) |
| A3 | Q and K arrive already normalized/rotated by the producer | Not checked |
| A4 | Q and K are stored as IEEE-754 binary16 (FP16). Converting float32 activations to FP16 is done by the producer and is the only lossy step before the binary32 output rounding | Design choice of this unit |
| A5 | Single clock domain, synchronous active-high reset | — |

Open questions:

- OQ1: Is FP16 the actual KV-cache storage format of the campaign? If the
  cache is BF16, this unit does not apply as-is (see 4, candidate C).
- OQ2: Real Q/K value ranges. No real Gemma capture exists in this directory;
  `tb/gen_vectors.py --real-q/--real-k` accepts one when the owner supplies it.
- OQ3: Can the K source deliver `P*16` bits per cycle? P=8 at 200 MHz is
  25.6 Gbit/s of K data. This unit does not prove any memory path.
- OQ4: Whether the softmax consumer wants binary32 or a fixed-point logit.

## 3. Numeric contract

- NUM-1: `q_data`/`k_data` coordinates are binary16 bit patterns. Normal,
  subnormal and signed-zero values are interpreted exactly:
  `(-1)^s * m * 2^(e-25)`, with `m = {exp!=0, frac}` (11 bits) and
  `e = max(exp, 1)`.
- NUM-2: The sum of all D products is accumulated **exactly** (no rounding,
  no saturation) in a two's-complement fixed-point accumulator with LSB
  weight `2^-48`. Width: 22 (product) + 60 (max exponent shift) + log2(D)
  + 1 sign = 91 bits for D = 256. Overflow is impossible by construction.
- NUM-3: `s_data[h*32 +: 32]` is the binary32 round-to-nearest-even of the
  exact sum times `2^-SCALE_SHIFT`. The result is always zero or a normal
  number (|sum| is in `[2^-48, 2^42)`), so there is no overflow, underflow
  or subnormal case. An exact zero sum is `+0`.
- NUM-4: A coordinate with exponent field 31 (Inf/NaN) sets
  `s_nonfinite[h]` for every head whose Q or shared K frame contains it.
  The numeric value is then defined, for determinism only, as if exponent 31
  were an ordinary binade (`m * 2^6`); consumers must not use it.
- NUM-5: The only rounding in the unit is the single final binary32 rounding
  (relative error ≤ 2^-24 of the exact FP16 dot product). Error against an
  unquantized float32 source additionally contains the producer's FP16
  rounding; `tb/gen_vectors.py` measures it into `accuracy.json`.

The label for this arithmetic is "FP16 inputs, exact accumulation, single
RNE to binary32". It is not a software float16/float32 accumulate loop and
will differ from one in the last bits (it is more accurate).

## 4. Microarchitecture candidates

| | Candidate | Verdict |
|-|-----------|---------|
| A | FP16 decode, 11x11 multiply, exact 91-bit (Kulisch) accumulate, one shared binary32 rounder | **Implemented.** Exact, order-independent, bit-reproducible against a rational-arithmetic oracle |
| B | FP16 inputs, floating-point adder tree with per-add rounding | Rejected: result depends on tree shape and P, so P=4 and P=8 would disagree; no clean oracle |
| C | BF16 inputs, exact accumulate | Rejected: 8-bit exponent needs a >500-bit accumulator per head |
| D | Signed fixed-point / int8-int16 quantized Q and K | Not implemented. Much smaller (no shifters, ~40-bit accumulator) but needs calibrated scales from real data (OQ2). The natural next candidate if A is too large |
| E | FP16 with a truncated accumulator window | Not implemented: saves LUTs but loses the exactness claim; needs real ranges (OQ2) |

Cost drivers of A, per lane (4·P lanes): one 11x11 multiplier (DSP48E2 or
LUTs), a 22→82-bit left shifter, an 83-bit negate; per head: P-1 adders of
~85 bits and a 91-bit accumulator. These are structural expectations, not
measurements.

## 5. Interfaces

Parameters: `D` (256), `P` (parallel coordinates per beat, power of two,
tested values 4 and 8), `H` (4), `OUT_DEPTH` (result FIFO depth, power of
two, default 2), `SCALE_SHIFT` (0). `BEATS = D/P`.

| Port | Dir | Width | Meaning |
|------|-----|-------|---------|
| `clk`, `rst` | in | 1 | clock; synchronous active-high reset |
| `q_valid/q_ready/q_last` | in/out/in | 1 | Q frame stream, `BEATS` beats |
| `q_data` | in | `H*P*16` | beat b: `Q[h][b*P+p]` at bits `(h*P+p)*16 +: 16` |
| `k_valid/k_ready/k_last` | in/out/in | 1 | K frame stream, `BEATS` beats per K vector |
| `k_data` | in | `P*16` | beat b: `K[b*P+p]` at bits `p*16 +: 16` |
| `s_valid/s_ready` | out/in | 1 | one beat per K frame, in K order |
| `s_data` | out | `H*32` | binary32 score of head h at `h*32 +: 32` |
| `s_nonfinite` | out | `H` | NUM-4 flag per head |
| `err_frame` | out | 1 | sticky until reset: a `q_last`/`k_last` disagreed with the internal beat counter |

- INTF-1: A transfer happens on a rising edge with `valid && ready`. A
  source holds `valid` and its payload stable until the transfer. Sources
  keep `valid` low while `rst` is high.
- INTF-2: Frame length is fixed at `BEATS`; the internal counter is the
  authority. `*_last` is checked only (`err_frame`).
- INTF-3: A Q frame is accepted only between K frames (`q_ready` is low
  while a K frame is partially received). K frames are accepted only after
  a complete Q frame and not while a Q frame is partially received.
- INTF-4: When both streams are at a frame boundary, Q has priority.
  `k_ready` therefore depends combinationally on `q_valid`. There is no
  combinational path from `k_valid` to `k_ready`, `q_valid` to `q_ready`,
  or from `s_ready` to any other output.
- INTF-5: A K frame uses the Q frame most recently completed before its
  first beat. Reloading Q does not disturb K frames already accepted.
- INTF-6: `s_valid`, `s_data`, `s_nonfinite` hold until `s_ready`. Results
  are never dropped: a new K frame starts only if a result FIFO slot is
  reserved for it (credit), so the datapath itself never stalls.
- INTF-7: K source stalls (gaps in `k_valid`) inside a frame are legal and
  do not change the result.

## 6. Cycle-level expectations (by construction, to be confirmed in sim)

- PERF-1: With `k_valid` and `s_ready` held high and no Q reload, one K
  frame is accepted every `BEATS` cycles (P=8: 32, P=4: 64) with no bubble
  between frames.
- PERF-2: Latency from the last K beat to `s_valid` is about
  `19 + log2(P) + H` cycles (26 for P=8, H=4). Constraint checked at
  elaboration: `BEATS >= H + clog2(ACC_W) + 5`.
- Derived, not measured: at 200 MHz, P=8 is 160 ns per K vector, P=4 is
  320 ns. These are QK-stream figures only.

## 7. Physical targets

- PHY-1: Out-of-context implementation on `xck26-sfvc784-2LV-c`, clock
  period configurable, default 200 MHz (5.000 ns).
- PHY-2: All ports are timed with ordinary input/output delays against the
  same clock (default 30 % of the period each, hold-side minimum 0.2 ns /
  0 ns). No false paths, multicycle paths or clock groups are used.
- PHY-3: A run passes only if post-route WNS ≥ 0, WHS ≥ 0 and no net is
  unrouted, partially routed or in conflict.
- Variants: P ∈ {4, 8} × multiplier ∈ {DSP48E2, LUT}.

## 8. Verification map

| Requirement | Evidence (all pending execution) |
|-------------|----------------------------------|
| NUM-1..3 | `tb/gen_vectors.py` directed cases: zeros, ones, max finite, min subnormal, catastrophic cancellation to `2^-48`, RNE ties up/down/negative, mantissa carry-out; random 16-bit finite patterns; bit-exact compare in `tb/qk_score_unit_tb.sv` |
| NUM-4 | directed Inf-in-K and NaN-in-one-Q-head cases |
| NUM-5 | `accuracy.json`: error vs exact dot of the unquantized float32 source, per synthetic distribution (and real capture if supplied) |
| Oracle independence | `model/qk_oracle.py` uses `fractions.Fraction` from the IEEE definition; `--selftest` cross-checks it against Python's own binary16/binary32 codecs |
| INTF-1,6,7 | TB modes 0–3 (no stall, random both sides, heavy back-pressure, starved source); output-stability check |
| INTF-2 | `+bad_last=1` run expects `err_frame` and still-correct data |
| INTF-3..5 | Q reloads between K frames in every vector set; K frames share Q across reloads |
| PERF-1 | TB prints accepted-frame cycle count in mode 0 |
| PHY-1..3 | `vivado/run_ooc.tcl` (owner-scheduled) |

No formal properties are written. No bounded or unbounded proof exists.

## 9. Evidence status and limitations

- **Nothing in this directory has been executed.** The session that wrote it
  was denied every run command (Python, Icarus, Verilator, Yosys), so the
  oracle, vector generator, testbench, RTL and all scripts are unrun. There
  are no simulation results, no accuracy numbers, no Yosys utilization and
  no timing. `results/` does not exist until `make metrics` is run.
- Syntax errors and functional bugs are therefore possible in every file.
- Vivado was not invoked by design; `vivado/run_ooc.tcl` is untested Tcl.
- All test stimulus is synthetic unless a real capture is supplied (OQ2).
- Yosys `synth_xilinx` numbers, once produced, are pre-placement estimates
  from a different mapper than Vivado and say nothing about timing.
- OOC timing covers this module with budgeted I/O delays only; it does not
  cover the K memory path, softmax, or top-level congestion.
- The chosen design, measured tradeoffs and remaining gaps must be filled in
  here after the runs; none are claimed now.

## 10. How to run

    make oracle          # oracle self-test
    make sim             # Icarus, P in {4,8} x 4 stall modes + framing-error run
    make verilate        # same testbench under Verilator
    make synth           # Yosys synth_xilinx, P in {4,8} x {dsp,nodsp}
    make metrics         # results/metrics.json from the logs above
    vivado -mode batch -source vivado/run_ooc.tcl -tclargs P 8 DSP 1 CLK_MHZ 200
