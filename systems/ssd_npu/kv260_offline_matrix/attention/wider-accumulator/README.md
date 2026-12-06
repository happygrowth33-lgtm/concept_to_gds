# Offline Streaming KV Attention Matrix (V1 Retained + V2 Wider Accumulation) & RTL Tile/DMA Scheduler

## 1. Scope & Explicit Non-Claims

- **Evaluated here (`build/kv260-max-campaign/offline-matrix/attention`):**
  1. **Offline IEEE-754 Numerical Verification (`240` runs per version on identical frozen vectors):** Compares Gemma-3-270M (`4` query heads sharing `1` FP16 KV head, `D = 256`, `15` `W=512` local + `3` global layers) against an independent dense `binary64` (`FP64`) reference across `L in {32, 512, 2048, 8192} × {local_w512, global} × T_b in {32, 64, 128}` (`3` seeds = `72` runs), `12` non-multiple tail lengths with `NaN`-poisoned padding (`72` runs), `W=512` circular ring-buffer wraparound, and `4` large-signed / cliff adversarial profiles (`96` runs).
  2. **V1 (`c_stream_online_v1.c` — Retained Rejected Baseline) vs. V2 (`c_stream_online_v2.c` — Wider Internal Accumulation, `FP32` Output):** Both run on the **bit-identical original `prng.py` (`0fbaafdd...`) and `c_dense_ref.c` (`bec7b4bd...`)** with **unrelaxed frozen tolerances**.
  3. **Actual RTL Simulation of `rtl/kv_attn_tile_sched.v` (`96` valid + `10` rejected runs):** Icarus Verilog simulation, Verilator `-Wall` lint (`0` warnings), and Yosys `xcup` synthesis covering tile/window/ring addressing, **34-bit separate local-ring (`256 KiB`) vs. linear (`seq_len * 512 B`) aperture wrap rejection**, **AXI4 4 KiB splitting down to `16 B` (`1` beat)**, DMA beat/stall counters, and **32-bit word-stride FNV-1a (`hash_stride_bytes = 4`)** descriptor digests.
- **Explicit Non-Claims:**
  - **No full RTL attention datapath claimed:** `kv_attn_tile_sched.v` schedules and verifies KV tile DMA descriptors/counters/stalls only; `Q·K^T`, `exp()`, and `P·V` arithmetic are evaluated in C99/Python offline models.
  - **Physical datapath timing is UNKNOWN:** No board, SSH, or Vivado runs were performed; V2 wider-datapath `Fmax`, rescale initiation interval, and routing congestion on `xck26` remain unimplemented and unmeasured.

---

## 2. V1 Retained Rejection vs. V2 Closure on Identical Vectors & Unrelaxed Frozen Tolerances

| Suite / Metric (`vs. dense_fp64` golden) | Frozen Limit | V1 (`binary32` internal) | V2 (`binary64` internal $\to$ `RNE` `binary32` out) | `RNE_fp32(dense_fp64)` Floor |
| --- | ---: | ---: | ---: | ---: |
| Canonical 24-pt Matrix (`72` runs) `max_abs_err` | `<= 1.0e-5` | `4.2238e-5` (**FAIL**, `12/24` pts) | **`2.3794e-7` (PASS, `0/24`)** | `2.3794e-7` |
| Tile Invariance (`T_b = 32, 64, 128`) `max_diff` | `<= 5.0e-6` | `5.3644e-7` (PASS) | **`1.1921e-7` (PASS)** | `0.0` |
| `W=512` Ring vs. Linear `max_diff` | `== 0.0` | `0.0` (PASS) | **`0.0` (PASS)** | `0.0` |
| Tail + `NaN`-Padding (`72` runs) `max_abs_err` | `<= 1.0e-5` | `5.3652e-5` (**FAIL**, `12/72` runs) | **`2.3757e-7` (PASS, `0/72`)** | `2.3757e-7` |
| Stress `large_signed_logits` (`[-14638, +14823]`) | `<= 1.0e-5` | `4.8639e-3` (**FAIL**) | **`1.8082e-6` (PASS)** | `1.8082e-6` |
| Stress `late_cliff_rescale` (`[-268.9, +268.9]`) | `<= 5.0e-5` | `3.5933e-4` (**FAIL**) | **`1.5233e-5` (PASS)** | `1.5233e-5` |
| Stress `early_cliff_decay` (`[-269.4, +269.4]`) | `<= 5.0e-5` | `9.9773e-4` (**FAIL**) | **`1.5138e-5` (PASS)** | `1.5138e-5` |
| Stress `large_signed_values` (`abs` / `rel`) | `<= 2.5e-4` / `1.0e-6` | `8.8156e-4` / `2.2256e-3` (**FAIL**) | **`2.9990e-5` / `5.8530e-8` (PASS)** | `2.9990e-5` / `5.8530e-8` |

### Mathematical Note on `FP32` Output Bounds & Triangle Inequality
1. **Why V2's `binary32` output satisfies all `vs. dense_fp64` gates:** Single final rounding `RN_32(y)` incurs at most $\frac{1}{2}\text{ulp}_{32}(y) = 2^{-24} \cdot 2^{\lfloor \log_2 |y| \rfloor}$ (`1.526e-5` on `[256, 512)` cliffs vs. `5.0e-5` limit; `3.052e-5` abs and $2^{-24} = 5.96e-8$ rel on `large_signed_values` vs. `2.5e-4` / `1.0e-6` limits). V1 failed because 256-term `binary32` `Q·K` dot rounding at `|logit| ~ 14,823` (`1 ULP = 9.77e-4`) perturbed `exp(s - m)` by `~1%` (`4.86e-3` output error) and alternating `±950` `binary32` `o_acc` cancellation lost `~14` bits (`2.23e-3` rel error).
2. **Inconsistency of simultaneous `|y - dense_fp64| <= 1e-5` AND `|y - v1_ripple_dense_fp32| <= 5e-6`:** Because `v1_ripple_dense_fp32` uses un-widened 256-term sequential `binary32` `Q·K`, `max |v1_ripple_dense_fp32 - dense_fp64| = 4.2212e-5 > 1.0e-5 + 5.0e-6 = 1.5000e-5`. By the triangle inequality, **no vector in $\mathbb{R}^{1024}$ can satisfy both**. Against `RNE_fp32(dense_fp64)`, V2 achieves `1.1921e-7 <= 5.0e-6` (`<= 1 ULP`).

---

## 3. V2 Hardware Cost & Unknown Timing Summary (`xck26`)

- **Unchanged vs. V1:** DDR4 KV traffic (`1,024 B/tok` FP16), ping-pong KV tile SRAM (`16 / 32 / 64` `RAMB36E2`), resident `FP32` `Q` SRAM (`4 KiB`), and `kv_attn_tile_sched.v` (`1,018` LUT2..6, `642` FFs, `6` `DSP48E2`).
- **Additional Datapath Cost:** Online `(m, l, o_acc)` state SRAM doubles from `4,128 B` to **`8,256 B` (`+2` `RAMB36E2`)**; `Q·K` lanes require exact `24b×11b = 35b` (`2` `DSP48E2`/lane) + 53b alignment/normalization (`~3–4×` adder LUTs vs. FP32, or 64b block-exponent `CARRY8` accumulators); online softmax + `P·V` requires >53b range-reduced `exp2` (`6–10` shared `DSP48E2`s + `~2k` LUTs) and `3–4` `DSP48E2`/lane (`53b×11b`) + 53b accumulation. **Routed `Fmax` and rescale initiation interval are UNKNOWN.**

---

## 4. Reproduction & Independent Replay Commands

```sh
python3 build/kv260-max-campaign/offline-matrix/attention/run_matrix.py
python3 build/kv260-max-campaign/offline-matrix/attention/replay_verify.py
python3 build/kv260-max-campaign/offline-matrix/attention/test_attention_matrix.py
```
