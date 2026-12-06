# Specification: Offline Streaming KV Attention Matrix & RTL Tile/DMA Scheduler (`kv_attn_tile_sched`)

## 1. Explicit Scope Statement

- **Included in this deliverable (`build/kv260-max-campaign/offline-matrix/attention`):**
  1. **Independent Dense Reference vs. Blockwise Online-Stable Softmax Numerical Simulation:** Bit-reproducible IEEE-754 offline numerical verification of Gemma-3-270M single-query-step Grouped-Query Attention (**4 query heads sharing 1 KV head**, head width `D = 256`, `K/V` in IEEE-754 **FP16**, `Q` and accumulators in IEEE-754 **FP32**, dense golden reference in **FP64** and two-pass **FP32**) across context lengths `L in {32, 512, 2048, 8192}`, attention modes `{local_w512, global}`, KV sequence tiles `T_b in {32, 64, 128}`, non-multiple tail lengths, ring-buffer wraparound, realistic signed random inputs, and large-magnitude adversarial signed inputs.
  2. **Actual Synthesizable RTL Simulation of Tile Address, Window Schedule, AXI4 4 KiB Burst Splitting, DMA Counters & Backpressure Stalls (`rtl/kv_attn_tile_sched.v`):** Cycle-accurate Icarus Verilog (`iverilog`/`vvp`) simulation, Verilator `-Wall` lint check, and Yosys UltraScale+ (`xcup`) synthesis check of the hardware KV-tile DMA descriptor generator, beat tracker, stall counters, and schedule digest, cross-checked 100% against an independent Python architectural model.
- **Explicit Non-Claims (Out of Scope):**
  - **No claim of full RTL attention datapath:** `kv_attn_tile_sched.v` implements the **tile address/window scheduler, AXI4 4 KiB burst splitter, beat/stall telemetry counters, and descriptor digest**, **not** the RTL FP16/FP32 `Q·K^T` dot-product array, hardware `exp()` unit, or `P·V` accumulator.
  - **No KV260 board, SSH, or Vivado execution:** All results here are deterministic offline simulations and synthesis/lint checks.

---

## 2. Target Gemma-3-270M Attention Parameters & Interfaces

### 2.1 Tensor Geometry & Numeric Formats
| Parameter | Symbol | Value | Notes |
| --- | :---: | :---: | --- |
| Transformer layers | $N_L$ | `18` | `15` sliding-window (`W = 512`) + `3` global layers |
| Query heads per layer | $H_q$ | `4` | Grouped-Query Attention (`4:1` Q-to-KV sharing) |
| KV heads per layer | $H_{kv}$ | `1` | Single shared `K` and `V` projection per layer |
| Head dimension | $D$ | `256` | `512 B/token` for `K` (FP16) and `512 B/token` for `V` (FP16) |
| Softmax scale | $s$ | $1/\sqrt{256} = 0.0625$ | Exact power-of-two in IEEE-754 (`2^-4`, zero rounding error) |
| Query vector (`Q`) | $Q \in \mathbb{R}^{4 \times 256}$ | IEEE-754 FP32 | `4,096 B` total on-chip (`1,024 B/head`), loaded once per layer |
| Key/Value cache (`K`, `V`) | $K, V \in \mathbb{F}_{16}^{L \times 256}$ | IEEE-754 FP16 | Stored in DDR4; `1,024 B/token` (`K + V`) = `64` 128-bit AXI beats/token |
| Sequence tile size | $T_b$ | `{32, 64, 128}` tokens | `K` tile = `16 / 32 / 64 KiB`; `V` tile = `16 / 32 / 64 KiB` |

### 2.2 Attention Window Semantics (`local_w512` vs. `global`)
Given decode sequence length $L \ge 1$ (where current token is at index $L - 1$ and valid causal context indices are $0 \dots L - 1$):
- **`global` mode (`local_mode = 0`):** Attends over `[start_tok, L - 1]` with `start_tok = 0` and effective attended length $L_{\text{eff}} = L$.
- **`local_w512` mode (`local_mode = 1`, $W = 512$):** Attends over `[start_tok, L - 1]` with `start_tok = max(0, L - 512)` and effective attended length $L_{\text{eff}} = \min(L, 512)$.
  - **Linear KV layout:** Tokens reside contiguously at `base_addr + tok_idx * 512`.
  - **Circular `W=512` ring-buffer KV layout (`ring_en = 1`):** Only the `512` most recent tokens are stored in a `256 KiB` (`512 × 512 B`) circular buffer per tensor (`K` and `V`), where logical token $t \in [\text{start\_tok}, L-1]$ maps to physical slot `(ring_head + (t - start_tok)) mod 512`. Any tile crossing slot `511 -> 0` splits cleanly into two contiguous DMA spans while preserving exact logical token count.

### 2.3 Blockwise Online-Stable Softmax Algorithm (Shared KV Across 4 Query Heads)
For each query head $h \in \{0, 1, 2, 3\}$, initialize in IEEE-754 FP32 (`-ffp-contract=off`, no fused multiply-add ambiguity):
$$m_h^{(0)} = -\infty, \qquad l_h^{(0)} = 0.0, \qquad \tilde{o}_h^{(0)}[0..255] = 0.0$$
Partition the $L_{\text{eff}}$ valid tokens into $N_{\text{tiles}} = \lceil L_{\text{eff}} / T_b \rceil$ tiles. For tile $j \in \{0, \dots, N_{\text{tiles}}-1\}$ with valid token count $t_{\text{valid}} = \min(T_b, L_{\text{eff}} - j T_b) \in [1, T_b]$:
1. **Shared `K` tile fetch:** Fetch `K` for the $t_{\text{valid}}$ valid tokens **once** from DDR (`512 * t_valid` bytes) and broadcast across all 4 query heads:
   $$S_{h, k} = 0.0625 \cdot \sum_{d=0}^{255} Q_{h, d} \cdot \text{FP32}(K_{\text{tok}(j, k), d}), \qquad k \in [0, t_{\text{valid}} - 1]$$
   *(Tail slots $k \ge t_{\text{valid}}$ are never fetched from DDR and never enter $\max$ or $\sum \exp$.)*
2. **Online max & safe rescaling per head $h$:**
   $$m_h^{\text{tile}} = \max_{0 \le k < t_{\text{valid}}} S_{h, k}, \qquad m_h^{\text{new}} = \max(m_h^{(j)}, m_h^{\text{tile}})$$
   $$\alpha_h = \begin{cases} 0.0 & \text{if } m_h^{(j)} = -\infty \\ \exp_{\text{fp32}}(m_h^{(j)} - m_h^{\text{new}}) & \text{otherwise} \end{cases}$$
   $$p_{h, k} = \exp_{\text{fp32}}(S_{h, k} - m_h^{\text{new}}), \qquad k \in [0, t_{\text{valid}} - 1]$$
3. **Shared `V` tile fetch & state update:** Fetch `V` for the $t_{\text{valid}}$ valid tokens **once** from DDR (`512 * t_valid` bytes) and update all 4 heads:
   $$l_h^{(j+1)} = \alpha_h \cdot l_h^{(j)} + \sum_{k=0}^{t_{\text{valid}}-1} p_{h, k}$$
   $$\tilde{o}_h^{(j+1)}[d] = \alpha_h \cdot \tilde{o}_h^{(j)}[d] + \sum_{k=0}^{t_{\text{valid}}-1} p_{h, k} \cdot \text{FP32}(V_{\text{tok}(j, k), d}), \qquad d \in [0, 255]$$
   $$m_h^{(j+1)} = m_h^{\text{new}}$$
4. **Final normalization (once after tile $N_{\text{tiles}}-1$):**
   $$O_h[d] = \tilde{o}_h^{(N_{\text{tiles}})}[d] / l_h^{(N_{\text{tiles}})}, \qquad d \in [0, 255]$$

### 2.4 Independent Dense Reference Specification
Derived directly from the mathematical attention definition without tiling or online rescaling:
- **FP64 Golden Reference (`dense_fp64`):** Upcasts `Q` (FP32) and `K, V` (FP16) to IEEE-754 `binary64`, computes all $L_{\text{eff}}$ logits over `[start_tok .. L-1]`, subtracts global $\max_t S_{h, t}$, evaluates `binary64` `exp`, normalizes by $\sum_t \exp(S_{h, t} - M_h)$, and accumulates $\sum_t P_{h, t} V_{t, d}$ in `binary64`.
- **Two-Pass Dense FP32 Reference (`dense_fp32`):** Same non-tiled two-pass algorithm executed strictly in IEEE-754 `binary32` (`-ffp-contract=off`).

---

## 3. RTL Module Interface & Cycle-Level Behavior (`kv_attn_tile_sched`)

### 3.1 Clock, Reset, and Ports
- **Clock domain:** Single synchronous clock `clk` (targeted at `200.0 MHz` on KV260 `xck26`, `5.0 ns` period).
- **Reset:** Synchronous active-low `rst_n`. On `!rst_n`, `busy`, `done`, `err_cfg`, `cmd_valid`, and all telemetry counters reset deterministically to `0` (`sched_digest` resets to FNV-1a offset basis `32'h811C9DC5` on `start`).
  - **Configuration inputs (sampled on `start && !busy`):**
  - `seq_len [15:0]`: Total sequence length $L \ge 1$ (`0` triggers single-cycle `err_cfg` + `done`).
  - `tile_tokens [7:0]`: Tile length $T_b \in \{32, 64, 128\}$ (any other value triggers `err_cfg` + `done`).
  - `local_mode`: `1'b1` = `W = 512` sliding window (`L_eff = min(seq_len, 512)`), `1'b0` = `global` (`L_eff = seq_len`).
  - `ring_en`: `1'b1` = circular `512`-slot physical ring buffer (`256 KiB` capacity) starting at `ring_head_tok [8:0]` (`0..511`); requires `local_mode = 1'b1`. `1'b0` = linear buffer indexed by logical token `0..seq_len-1`.
  - `k_base_addr [31:0]`, `v_base_addr [31:0]`: `16 B`-aligned DDR physical base addresses (`addr[3:0] != 0` triggers `err_cfg`).
  - **Extended-precision (`34-bit`) aperture / no-wrap validation (separate linear vs. local-ring extent):**
    - **Linear extent (`ring_en == 0`, both `global` and linear `local_w512`):** Accessed tokens end at index `seq_len - 1`, so the required address extent from `base` is `extent_bytes = seq_len * 512` (`34'd(seq_len) << 9`, up to `65,535 * 512 = 33,553,920 B`).
    - **Local-ring extent (`ring_en == 1 && local_mode == 1`):** Accessed tokens wrap inside the fixed `512`-slot circular ring buffer `[base, base + 262,144)`, so the required address extent from `base` is `extent_bytes = 512 * 512 = 262,144 B` (`256 KiB`), independent of `seq_len` (allowing e.g. `seq_len = 8192` at `base = 0xFFFC_0000`, whereas linear `seq_len = 8192` at `0xFFFC_0000` is rejected).
    - **No-wrap check:** Computed in **34-bit unsigned arithmetic** before any command issues:
      `({2'b00, k_base_addr} + extent_bytes <= 34'h1_0000_0000) && ({2'b00, v_base_addr} + extent_bytes <= 34'h1_0000_0000)`.
      Any configuration that would cross `0x1_0000_0000` (such as `base = 0xFFFF_FFF0` with `seq_len >= 1`) is rejected in 1 cycle with `err_cfg = 1`, `done = 1`, `dma_cmd_count = 0`.
- **DMA Burst Command Handshake (`cmd_valid` / `cmd_ready`):**
  - Emits AXI4-compliant read burst commands in strict tile order (`Tile 0 K bursts -> Tile 0 V bursts -> Tile 1 K bursts -> Tile 1 V bursts ...`):
    - `cmd_addr [31:0]`: Burst start byte address (`16 B`-aligned).
    - `cmd_bytes [12:0]`: Exact transfer byte count in **`[16, 4096]`** (multiple of `16 B`), guaranteed never to cross an AXI4 `4 KiB` (`0x1000`) boundary and never to cross the `512`-slot ring end when `ring_en = 1`. In particular, a `16 B`-aligned base `16 B` below a `4 KiB` boundary (e.g., `0x...FFF0`) legally emits a **`16 B` (`1`-beat) minimum burst** up to the `4 KiB` page boundary.
    - `cmd_beats [8:0]`: `16 B` beat count (`cmd_bytes >> 4`, in **`[1, 256]`**, corresponding to AXI4 `arlen = cmd_beats - 1` in **`[0, 255]`**).
    - `cmd_is_v`: `1'b0` = `K` sub-burst, `1'b1` = `V` sub-burst.
    - `cmd_tile_idx [11:0]`: Logical tile index $j$.
    - `cmd_tile_valid_tok [7:0]`: Valid tokens $t_{\text{valid}} \in [1, T_b]$ in tile $j$.
    - `cmd_tile_last_sub`: `1'b1` on the final 4 KiB / ring-wrap sub-burst of the current `K` or `V` tile phase.
    - `cmd_seq_last`: `1'b1` on the very last `V` sub-burst of the entire sequence.
- **DMA Data Beat Stream & Stall Tracking (`rdata_beat_valid` / `rdata_beat_ready` / `consumer_beat_ready`):**
  - Models/tracks every `128-bit` (`16 B`) returning R-channel beat through consumer backpressure (`consumer_beat_ready == 0` stalls R-channel consumption). `done` asserts only after all `cmd_valid` bursts have been accepted **and** all `total_beats` (`64 * L_eff` beats = `1024 * L_eff` bytes) have been consumed.
- **Telemetry Counters & 32-Bit Word-Stride Descriptor Digest (`sched_digest`):**
  - Counters: `tiles_issued [15:0]`, `valid_kv_tokens [15:0]`, `dma_cmd_count [19:0]`, `k_bytes_read [31:0]`, `v_bytes_read [31:0]`, `total_beats [23:0]`, `split_4k_count [19:0]`, `ring_wrap_splits [15:0]`, `busy_cycles [31:0]`, `stall_cmd_cycles [31:0]`, `stall_data_cycles [31:0]`.
  - **Exact `sched_digest [31:0]` specification (32-bit word-stride FNV-1a):**
    - Initialized to `32'h811C9DC5` on `start` (and reset).
    - On each accepted burst command (`cmd_valid && cmd_ready`), mixes **two 32-bit words** (`4-byte` word stride, **not** 1-byte stride) modulo $2^{32}$ with prime `32'h01000193`:
      1. `word0 = cmd_addr[31:0]`
      2. `word1 = {cmd_seq_last, cmd_tile_last_sub, cmd_is_v, cmd_tile_idx[11:0], cmd_tile_valid_tok[7:0], cmd_beats[8:0]}`
      3. `h1 = ((sched_digest ^ word0) * 32'h01000193) & 32'hFFFF_FFFF`
      4. `sched_digest' = ((h1 ^ word1) * 32'h01000193) & 32'hFFFF_FFFF`

---

## 4. Requirements & Verification Criteria

| ID | Requirement | Target / Pass Criterion |
| --- | --- | --- |
| `ATTN-REQ-001` | Exact IEEE-754 FP16 K/V storage & 4Q:1KV broadcast | Exhaustive `65,536`-codepoint FP16 codec check; each KV tile read once (`k_bytes = v_bytes = 512 * L_eff`) across 4 query heads (`4x` KV DDR reduction). |
| `ATTN-REQ-002` | Full matrix coverage (`4 × 2 × 3 = 24` points) | Deterministic sweep over `L in {32, 512, 2048, 8192} × {local_w512, global} × T_b in {32, 64, 128}` across 3 signed random seeds (`72` runs). |
| `ATTN-REQ-003` | Standard numerical accuracy vs. independent dense references | `0` `NaN`/`Inf`; `max_abs_err <= 5.0e-6` vs. `dense_fp32` (pure online-tiling difference) and `max_abs_err <= 2.5e-5` vs. `dense_fp64` golden (8-level pairwise FP32 `Q·K` tree) across all 72 matrix runs. |
| `ATTN-REQ-004` | Tile-size invariance (`T_b = 32` vs. `64` vs. `128`) | Pairwise max output difference across `T_b in {32, 64, 128}` on identical `(L, mode, seed)` inputs `<= 5.0e-6`; identical `valid_kv_tokens` and `k_bytes + v_bytes`. |
| `ATTN-REQ-005` | Non-multiple tail & short-sequence edge handling | Exact masking/clipping for `L in {1, 31, 33, 63, 65, 127, 129, 511, 513, 2047, 2053, 8191}` including `L < T_b` (`L=32` with `T_b=64,128` and `L=1`), reading zero out-of-bounds `NaN`-poisoned slots and keeping `max_abs_err <= 2.5e-5` vs. `dense_fp64` (`<= 5.0e-6` vs. `dense_fp32`). |
| `ATTN-REQ-006` | `local_w512` circular ring-buffer equivalence | Circular `512`-slot ring-buffer KV layout with nonzero wrap offset produces bit-identical FP32 outputs (`max_diff == 0.0`) to linear `[L-512 .. L-1]` layout across all `T_b`. |
| `ATTN-REQ-007` | Large signed & adversarial cliff stability | Zero `NaN`/`Inf` under `±450` scaled logits (where naive `exp` overflows FP32 `>88.72`), `+115 -> -154 -> +269` late-tail max cliff, `+269 -> -160` early cliff, and `±2048` signed `V` (`max_abs_err <= 5.0e-4` vs. `dense_fp32` and `<= 2.0e-3` vs. `dense_fp64`, bounded by IEEE-754 binary32 ULP at `|logit|~450` and `|V|=2048`). |
| `ATTN-REQ-008` | AXI4 4 KiB boundary, `16 B` min burst & 34-bit no-wrap legality | Every valid `cmd_valid` satisfies `16 <= cmd_bytes <= 4096` (`1 <= cmd_beats <= 256`), `(cmd_addr & ~32'hFFF) == ((cmd_addr + cmd_bytes - 1) & ~32'hFFF)`, `k_bytes_read == v_bytes_read == 512 * L_eff`; bases near `0xFFFF_FFF0` / `4 GiB` end never wrap 32 bits, rejecting overflows with `err_cfg = 1` using separate linear (`seq_len * 512`) vs. local-ring (`262,144 B`) 34-bit extents. |
| `ATTN-REQ-009` | RTL backpressure stall invariance | `sched_digest`, `tiles_issued`, `dma_cmd_count`, `k_bytes_read`, `v_bytes_read`, and `total_beats` are **100% invariant** between zero-stall and seeded `cmd_ready` + `beat_ready` stall runs, while `stall_cmd_cycles` and `stall_data_cycles` match cycle accounting. |
| `ATTN-REQ-010` | Python-vs-RTL bit-exact schedule cross-check | 100% exact match on `tiles_issued`, `valid_kv_tokens`, `dma_cmd_count`, `k_bytes_read`, `v_bytes_read`, `total_beats`, `split_4k_count`, `ring_wrap_splits`, and `sched_digest` across all matrix + edge + unaligned-4KiB tests. |
| `ATTN-REQ-011` | Clean static lint & UltraScale+ synthesis check | `verilator --lint-only -Wall` reports `0` warnings; `yosys synth_xilinx -family xcup` synthesizes cleanly with reported LUT/FF counts. |
| `ATTN-REQ-012` | Deterministic machine-readable outputs & SHA-256 digests | Re-running produces identical `matrix_results.json`, `rtl_sim_results.json`, `summary.json`, and `artifacts.sha256`. |

---

## 5. Assumptions & Open Questions

- **Assumptions:**
  1. Single-query decode (`M = 1` token per layer call, `4` Q heads sharing `1` KV head) is the primary streaming KV target; prefill uses tiled GEMM + causal block masking.
  2. `Q` (`4 × 256` FP32 = `4 KiB`) is quantized/cast or kept in FP32 on-chip registers/BRAM once per layer; `K` and `V` remain in IEEE-754 FP16 (`512 B/tok` each) in DDR4.
  3. On KV260 (`xck26`, `200 MHz`), `K` and `V` tiles use ping-pong `RAMB36E2` buffers (`16 / 32 / 64` `RAMB36E2` for `T_b = 32 / 64 / 128`) so DDR burst fetch overlaps 4-head dot/PV compute.
- **Open Questions (for full-datapath RTL phase if long-context `L >= 8192` becomes target):**
  1. Whether hardware `exp(x)` in a future datapath RTL should use base-2 `exp2(x * log2(e))` piecewise-polynomial LUT (`~1 ULP` FP16/BF16 or `~2^-20` FP32) vs. shared PS/PL hybrid reduction.
  2. Whether `K/V` cache at `L >= 8192` should quantize from FP16 (`1 KiB/tok`) to `Q8_0` (`544 B/tok`) to nearly halve global-layer DDR traffic.
