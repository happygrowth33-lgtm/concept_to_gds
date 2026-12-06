# Specification: Offline Streaming KV Attention Matrix (V1 Retained + V2 Wider Accumulation) & RTL Tile/DMA Scheduler (`kv_attn_tile_sched`)

## 1. Explicit Scope Statement

- **Included in this deliverable (`build/kv260-max-campaign/offline-matrix/attention`):**
  1. **Independent Dense Reference vs. Blockwise Online-Stable Softmax Numerical Simulation (V1 & V2 on Identical Vectors & Frozen Tolerances):**
     - Evaluates Gemma-3-270M single-query-step Grouped-Query Attention (**4 query heads sharing 1 KV head**, head width `D = 256`, `K/V` in IEEE-754 **FP16**, `Q` and final output `O` in IEEE-754 **FP32**, dense golden reference in **FP64**) across `L in {32, 512, 2048, 8192} × {local_w512, global} × T_b in {32, 64, 128}`, non-multiple tail lengths, `W=512` ring-buffer wraparound, realistic signed random inputs, and large-magnitude adversarial signed inputs (`240` runs total on identical frozen `prng.py` vectors, SHA-256 `0fbaafdd...`).
     - **V1 (`c_stream_online_v1.c` — Retained Rejected Baseline):** Uses `binary32` sequential `Q·K` dot accumulation and `binary32` online `(m_h, l_h, o_acc_h)` state. Retained unaltered to preserve its exact failure record (`12/24` canonical points, `12/72` tail runs, `55/96` stress abs, `67/96` stress rel; max stress abs error `4.864e-3`) against the frozen `dense_fp64` gate.
     - **V2 (`c_stream_online_v2.c` / `c_stream_online.c` — Wider Internal Accumulation, `binary32` Output):** Uses exact `35-bit` (`24b × 11b`) products accumulated in IEEE-754 `binary64` (`53-bit` significand) for `Q·K` and `binary64` online `(m_h, l_h, exp, o_acc_h)` state, rounding **once** (`RNE`) to `binary32` at the output port `out_f32[4][256]`. Satisfies **all** frozen `vs. dense_fp64` tolerances on all `240` runs without relaxing any threshold or changing any input vector.
  2. **Actual Synthesizable RTL Simulation of Tile Address, Window Schedule, 34-Bit Aperture No-Wrap Guard, AXI4 4 KiB Burst Splitting, DMA Counters & Backpressure Stalls (`rtl/kv_attn_tile_sched.v`):**
     - Cycle-accurate Icarus Verilog (`iverilog`/`vvp`) simulation (`96` valid schedule/stall runs + `10` rejected wrap/illegal checks = `106` invocations), Verilator `-Wall` lint (`0` warnings), and Yosys UltraScale+ (`xcup`) synthesis, cross-checked 100% against an independent Python oracle and external `check-schedule.py`.
- **Explicit Non-Claims & Hardware Cost / Unknown Timing Disclosure:**
  - **No claim of full RTL attention datapath:** `kv_attn_tile_sched.v` implements only the **tile/window/ring/4KiB DMA scheduler, counters, stall tracking, and 32-bit word-stride FNV-1a digest**, **not** the `Q·K^T` dot-product array, `exp()`, or `P·V` accumulator.
  - **No KV260 board, SSH, or Vivado execution:** All results are deterministic offline simulations and static/synthesis checks.
  - **V2 Hardware Cost & Unknown Physical Timing (see §5):** V2 leaves DDR KV bandwidth (`1 KiB/tok` FP16) and KV tile ping-pong BRAM (`16/32/64` `RAMB36E2`) unchanged, doubles online state SRAM (`4,128 B -> 8,256 B`, `+2` `RAMB36E2`), and requires wider `24b×11b -> 53b/64b` accumulation (`2` `DSP48E2`/lane for `Q·K`, `3–4` `DSP48E2`/lane for `P·V`, plus 53-bit alignment/normalization shifters and >53-bit range-reduced `exp2`). Actual FPGA `Fmax`, pipeline initiation interval under `m_new > m_prev` rescales, routing congestion, and end-to-end token/s impact are **UNIMPLEMENTED AND UNKNOWN**.

---

## 2. Target Gemma-3-270M Attention Parameters & Precision Contracts

### 2.1 Tensor Geometry & Numeric Formats
| Parameter | Symbol | V1 (Retained Rejected) | V2 (Wider Accumulation) | Notes |
| --- | :---: | --- | --- | --- |
| Transformer layers | $N_L$ | `18` | `18` | `15` sliding-window (`W = 512`) + `3` global |
| Query / KV heads | $H_q : H_{kv}$ | `4 : 1` | `4 : 1` | `4x` shared KV DDR reuse (`D = 256`, `s = 0.0625 = 2^-4`) |
| Query input (`Q`) | $Q \in \mathbb{F}_{32}^{4 \times 256}$ | `binary32` (`4 KiB`) | `binary32` (`4 KiB`) | Must stay `binary32` (rounding `Q` to `FP16` breaks `1e-5` by `~2.35e-2`) |
| Key / Value (`K, V`) | $K, V \in \mathbb{F}_{16}^{L \times 256}$ | `binary16` (`1 KiB/tok`) | `binary16` (`1 KiB/tok`) | Identical DDR footprint & burst schedule |
| `Q·K` dot accumulator | $\sum_{d=0}^{255} Q_{h,d} K_{t,d}$ | Sequential `binary32` (`24b`) | `binary64` (`53b`, exact `35b` prod + `18` guard bits) | Eliminates `O(256 * u_32 * |dot|)` logit drift (`0.00486` V1 stress error) |
| Online `(m_h, l_h, exp)` | $m_h, l_h, \alpha_h, p_{h,k}$ | `binary32` (`expf`) | `binary64` (`exp`) | Eliminates logit-cliff quantization at `|s| ~ 14,822` |
| Weighted value `o_acc` | $\tilde{o}_h[0..255]$ | `binary32` (`4,096 B`) | `binary64` (`8,192 B`) | Eliminates `±950` alternating `V` cancellation noise (`2.23e-3` V1 rel err) |
| Final output `O` | $O \in \mathbb{F}_{32}^{4 \times 256}$ | `binary32` (`o_acc / l`) | `binary32` (`(float)(o_acc64 / l64)`) | Single final IEEE-754 round-to-nearest-even (`RNE`) to `FP32` |

### 2.2 Mathematical Bounds of Final `binary32` Output vs. `dense_fp64` & Triangle-Inequality Proof
1. **Irreducible `binary32` Final-Output Rounding Floor (`RNE_fp32(dense_fp64)`):**
   Any implementation emitting IEEE-754 `binary32` (`24`-bit significand, unit roundoff $u_{32} = 2^{-24} \approx 5.9605 \times 10^{-8}$) has minimum error $| \text{RN}_{32}(y) - y | \le \frac{1}{2}\text{ulp}_{32}(y) = 2^{-24} \cdot 2^{\lfloor \log_2 |y| \rfloor}$:
   - Canonical matrix & tails (`|y| < 8`): $\frac{1}{2}\text{ulp}_{32} \le 8 \cdot 2^{-24} = 4.77 \times 10^{-7} \le 1.0 \times 10^{-5}$ (observed `V2` max: **`2.379e-7`**).
   - `large_signed_logits` (`|y| < 64`, despite `|logit| <= 14,823`): $\frac{1}{2}\text{ulp}_{32} \le 32 \cdot 2^{-24} = 1.91 \times 10^{-6} \le 1.0 \times 10^{-5}$ (observed `V2` max: **`1.808e-6`**, bit-identical to `RNE_fp32(dense_fp64)`).
   - `late_cliff_rescale` & `early_cliff_decay` (`|y| \in [256, 270)`): $\frac{1}{2}\text{ulp}_{32}(269) = 256 \cdot 2^{-24} = 2^{-16} = 1.5259 \times 10^{-5} \le 5.0 \times 10^{-5}$ (observed `V2` max: **`1.523e-5`** and **`1.514e-5`**, bit-identical to `RNE_fp32(dense_fp64)`).
   - `large_signed_values` (`|y| < 1024`, alternating `±950` cancellation): $\frac{1}{2}\text{ulp}_{32} \le 512 \cdot 2^{-24} = 3.0518 \times 10^{-5} \le 2.5 \times 10^{-4}$ and relative error $\le u_{32} = 5.9605 \times 10^{-8} \le 1.0 \times 10^{-6}$ (observed `V2`: **`abs = 2.999e-5`**, **`rel = 5.853e-8`**, bit-identical to `RNE_fp32(dense_fp64)`).
2. **Inconsistency of Simultaneous `vs. dense_fp64 <= 1.0e-5` AND `vs. v1_ripple_dense_fp32 <= 5.0e-6` (Triangle Inequality):**
   In `c_dense_ref.c`, `out_fp32_twopass` accumulates `D = 256` `Q·K` products sequentially in `binary32`, so on the frozen canonical matrix vectors (`L=8192, global`), the two references themselves diverge by:
   $$\Delta_{\text{ref}} = \max_i \left| \text{dense\_fp32\_twopass}[i] - \text{dense\_fp64}[i] \right| = 4.221210 \times 10^{-5}$$
   By the triangle inequality, for **any** candidate output $y \in \mathbb{R}^{1024}$:
   $$\| y - \text{dense\_fp64} \|_\infty + \| y - \text{dense\_fp32\_twopass} \|_\infty \ge \Delta_{\text{ref}} = 4.221210 \times 10^{-5} > 1.0 \times 10^{-5} + 5.0 \times 10^{-6} = 1.5 \times 10^{-5}$$
   Hence **no real or `binary32` vector can satisfy both simultaneously**: V1 satisfies `vs. dense_fp32_twopass` (`1.788e-6`) and fails `vs. dense_fp64` (`4.224e-5`), whereas V2 satisfies `vs. dense_fp64` (`2.379e-7 <= 1.0e-5`) and `vs. RNE_fp32(dense_fp64)` (`1.192e-7 <= 5.0e-6`, `<= 1 ULP`), which necessarily places V2 at `4.220e-5` from `dense_fp32_twopass`. Both distances are reported explicitly without relaxing `1.0e-5` vs. `dense_fp64`.

---

## 3. RTL Module Interface & Cycle-Level Behavior (`kv_attn_tile_sched`)

- **Clock & Reset:** Single synchronous clock `clk` (`200.0 MHz` nominal), synchronous active-low `rst_n`.
- **Extended-Precision (`34-bit`) Aperture / No-Wrap Guard (Separate Local-Ring vs. Linear Extent):**
  - **Linear extent (`ring_en == 0`, both `global` and linear `local_w512`):** `extent_bytes = seq_len * 512` (`34'd(seq_len) << 9`).
  - **Local-ring extent (`ring_en == 1 && local_mode == 1`):** `extent_bytes = 512 * 512 = 262,144 B` (`256 KiB` circular ring buffer `[base, base + 262,144)`).
  - **No-wrap check:** `({2'b00, k_base_addr} + extent_bytes <= 34'h1_0000_0000) && ({2'b00, v_base_addr} + extent_bytes <= 34'h1_0000_0000)`. Violations (e.g., `0xFFFF_FFF0` with `seq_len >= 1`, or linear `L=8192` at `0xFFFC_0000`) assert `err_cfg = 1, done = 1, dma_cmd_count = 0` in 1 cycle before issuing any burst.
- **DMA Burst Command Handshake (`cmd_valid` / `cmd_ready`):**
  - `cmd_addr [31:0]` (`16 B`-aligned), `cmd_bytes [12:0]` in **`[16, 4096]`** (multiple of `16 B`; `16 B` / `1`-beat minimum burst when `16 B`-aligned `0x...FFF0` crosses a `4 KiB` boundary), `cmd_beats [8:0]` in **`[1, 256]`** (`arlen = cmd_beats - 1` in `[0, 255]`), `cmd_is_v`, `cmd_tile_idx [11:0]`, `cmd_tile_valid_tok [7:0]`, `cmd_tile_last_sub`, `cmd_seq_last`.
- **32-Bit Word-Stride Descriptor Digest (`sched_digest [31:0]`):**
  - Initialized to `32'h811C9DC5`; on each `cmd_valid && cmd_ready`, hashes two 32-bit words (`hash_stride_bytes = 4`, prime `32'h01000193` mod $2^{32}$):
    - `word0 = cmd_addr[31:0]`
    - `word1 = {cmd_seq_last, cmd_tile_last_sub, cmd_is_v, cmd_tile_idx[11:0], cmd_tile_valid_tok[7:0], cmd_beats[8:0]}`
    - `h1 = ((sched_digest ^ word0) * 32'h01000193) & 32'hFFFF_FFFF`
    - `sched_digest' = ((h1 ^ word1) * 32'h01000193) & 32'hFFFF_FFFF`

---

## 4. Frozen Requirements & Verification Criteria (Unrelaxed)

| ID | Requirement | Frozen Target / Pass Criterion | V1 Verdict | V2 Verdict |
| --- | --- | --- | :---: | :---: |
| `ATTN-REQ-001` | Exact IEEE-754 FP16 K/V storage & 4Q:1KV broadcast | `65,536`-codepoint FP16 codec exact; `k_bytes = v_bytes = 512 * L_eff`. | PASS | PASS |
| `ATTN-REQ-002` | Full matrix coverage (`4 × 2 × 3 = 24` points × 3 seeds) | `72` seeded runs over `L in {32, 512, 2048, 8192} × {local_w512, global} × T_b in {32, 64, 128}`. | PASS | PASS |
| `ATTN-REQ-003` | Canonical matrix accuracy vs. `dense_fp64` golden | `0` `NaN`/`Inf`; `max_abs_err <= 1.0e-5` vs. `dense_fp64` (`<= 5.0e-6` vs. `RNE_fp32(dense_fp64)`; see §2.2 for `v1_ripple_dense_fp32` triangle-inequality proof). | **FAIL** (`4.224e-5`) | **PASS** (`2.379e-7`) |
| `ATTN-REQ-004` | Tile-size invariance (`T_b = 32` vs. `64` vs. `128`) | Pairwise max diff `<= 5.0e-6` on identical `(L, mode, seed)` inputs. | PASS (`5.36e-7`) | PASS (`1.19e-7`) |
| `ATTN-REQ-005` | Non-multiple tail & `NaN`-padding clipping (`72` runs) | `0` `NaN`/`Inf` with `NaN`-padded buffers; `max_abs_err <= 1.0e-5` vs. `dense_fp64`. | **FAIL** (`5.365e-5`) | **PASS** (`2.376e-7`) |
| `ATTN-REQ-006` | `local_w512` circular ring-buffer equivalence | `512`-slot ring with `NaN`-poisoned unused slots matches linear bit-for-bit (`0.0`). | PASS (`0.0`) | PASS (`0.0`) |
| `ATTN-REQ-007` | Large signed & cliff adversarial stability (`96` runs) | `0` `NaN`/`Inf`; `large_signed_logits <= 1.0e-5`, `cliffs <= 5.0e-5`, `large_signed_values abs <= 2.5e-4` & `rel <= 1.0e-6` vs. `dense_fp64`. | **FAIL** (`4.864e-3`) | **PASS** (`<= 2.999e-5` abs, `5.85e-8` rel) |
| `ATTN-REQ-008` | AXI4 4 KiB, `16 B` min burst & 34-bit no-wrap legality | `96` valid + `10` rejected wrap/illegal RTL runs; separate `256 KiB` ring vs. `seq_len*512` linear extent; `min_burst_bytes == 16`. | PASS | PASS |
| `ATTN-REQ-009` | RTL backpressure stall invariance | Identical `sched_digest`, commands, bytes, beats, and splits across zero-stall and LFSR-stall modes. | PASS | PASS |
| `ATTN-REQ-010` | Python-vs-RTL & external `check-schedule.py` match | `0` mismatches across all `96` valid + `10` rejected RTL runs (`hash_stride_bytes = 4`). | PASS | PASS |
| `ATTN-REQ-011` | Clean static lint & UltraScale+ synthesis check | `verilator --lint-only -Wall` `0` warnings; `iverilog -Wall` `0` warnings; Yosys `xcup` cell report. | PASS | PASS |
| `ATTN-REQ-012` | Deterministic machine-readable outputs & replay | Reproducible JSON outputs, `artifacts.sha256`, and standalone `replay_verify.py`. | PASS | PASS |

---

## 5. V2 Hardware Implementation Cost & Unknown Timing Assessment (KV260 `xck26`)

| Subsystem | V1 (`binary32` internal) | V2 (`binary64` internal, `binary32` output) | Delta / Hardware Note |
| --- | --- | --- | --- |
| `kv_attn_tile_sched` (RTL implemented) | `1,018` LUT2..6, `642` FFs, `6` `DSP48E2` | **Identical** (`1,018` LUT2..6, `642` FFs, `6` `DSP48E2`) | Measured via Yosys `synth_xilinx -family xcup` |
| Shared `K+V` ping-pong tile SRAM | `16 / 32 / 64` `RAMB36E2` (`T_b = 32/64/128`) | **Identical** (`16 / 32 / 64` `RAMB36E2`) | `K, V` stay `FP16` (`1 KiB/tok` DDR unchanged) |
| Resident `Q` SRAM (`4 × 256` FP32) | `4 KiB` (`2` `RAMB36E2` or LUTRAM) | **Identical** (`4 KiB`) | Keeps `24b` query mantissa (`FP16` `Q` fails `1e-5`) |
| Online `(m, l, o_acc)` state SRAM | `4,128 B` (`2` `RAMB36E2`) | **`8,256 B` (`4` `RAMB36E2`)** | `+2` `RAMB36E2` (`+1.39%` of XCK26's `144` BRAMs) |
| `Q·K` MAC lane (`P = 8`..`32` lanes) | `1–2` `DSP48E2` + `24b` FP adder/lane | **`2` `DSP48E2`/lane** (`24b×11b=35b` exact) + **53b FP64 align/norm** (~`3–4×` adder LUTs, or `int64` block-exponent `CARRY8` tree) | Unimplemented in RTL; timing **UNKNOWN** |
| Online `exp()` + `P·V` lane | `expf` LUT/poly + `1–2` `DSP48E2`/lane | **>53b range-reduced `exp2`** (`6–10` DSPs + `~2k` LUTs shared) + **`3–4` `DSP48E2`/lane** (`53b×11b`) + 53b adder | Unimplemented in RTL; `Fmax` & rescale II **UNKNOWN** |
