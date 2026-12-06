# FFN-FIX3-20261207: Area-Bounded Weight-Stationary Prefill Q8_0 Projection RTL Specification

## 1. Objective & Scope

Design, synthesize-check, and cycle-simulate a real, area-bounded **weight-stationary prefill RTL operator** (`prefill_ws_proj`) for Gemma-3-270M `Q8_0` linear projections (`640`-element input width = `20` `Q8_0` 34-byte blocks/row; `ffn_gate = 2048` rows, `ffn_up = 2048` rows, fused `gate+up = 4096` rows, `QKV = 1536` rows) that:
1. Preserves the **exact `Q8_0` 34-byte block format** and **bit-exact signed `Q24.40` (`LSB = 2^-40`) arithmetic** of `offline-matrix/projections/rtl/{kv_q8_block.v, projections.v}`.
2. Streams `batch_len` (`1 <= batch_len <= MAX_BATCH`, default `MAX_BATCH = 8`, optional `MAX_BATCH = 32`) distinct quantized prompt-token activation vectors once into an on-chip activation SRAM, then **streams the real `Q8_0` weight matrix ONCE** from a single `128-bit` (`16 B/beat`) port into an **area-bounded 2-row ping-pong weight tile buffer (`2 × 20 × 34 B = 1.37 KiB`)**, reusing each stationary weight row across all `batch_len` prompt positions.
3. Measures actual cycle-accurate RTL behavior (no roofline formulas, no `×B` extrapolation, no inferred whole-model `tok/s`), comparing:
   - **Baseline (`projections.v`, `B = 1` repeated `B` times sequentially):** Same `1 × 128-bit` port and `1 × kv_q8_block` (`32` INT8 products/cycle) compute budget, re-reading weights on every token.
   - **Candidate 1 (`prefill_ws_proj` with `TOK_LANES = 1` — Same Compute & Same Port Budget):** `1 × 128-bit` input port and `1 × kv_q8_block` + `1 × Q40` scale/accumulate pipeline, replaying `b = 0 .. batch_len - 1` sequentially from the stationary ping-pong weight row buffer while the alternate bank prefetches row `r + 1`.
   - **Candidate 2 (`prefill_ws_proj` with `TOK_LANES = 4` and `TOK_LANES = 8` — Optional Parallel Token MAC Lanes on the Same Single `128-bit` Port):** Broadcasts each stationary weight block across `TOK_LANES` parallel per-token `kv_q8_block + Q40` pipelines (`ceil(batch_len / TOK_LANES)` passes/row).
4. **Explicit Boundaries / Non-Claims:** No Vivado execution or KV260 board run is performed in this task (OOC-ready RTL, wrapper, and Tcl/parameter files are published with `RTL_READY` for downstream physical characterization). No whole-model `tok/s` is inferred from operator cycles.

---

## 2. Interfaces, Clock, Reset & Microarchitecture (`prefill_ws_proj`)

### 2.1 Parameters & Ports
- **Parameters:**
  - `MAX_BATCH` (`integer`, default `8`; verified at `8` and `32`, must be a multiple of `TOK_LANES`).
  - `TOK_LANES` (`integer`, default `1`; verified at `1`, `4`, and `8`).
- **Clock & Reset:** Single clock `clk`; synchronous active-low `resetn` clearing `busy`, `done`, `err_cfg`, valid pipelines, and bank occupancy.
- **Command & Stream Ports:**
  - `start`: 1-cycle launch pulse sampled in `IDLE` (`!busy`). Latches `batch_len [5:0]`, `rows [31:0]`, and `row_base [31:0]`.
  - **Config guard:** `batch_len == 0` or `batch_len > MAX_BATCH` asserts `err_cfg <= 1'b1` and `done <= 1'b1` in 1 cycle with zero beats consumed. `rows == 0` with legal `batch_len` consumes the `batch_len * 43` activation beats (or `0` weight beats) and completes cleanly with `outputs_emitted == 0` (`PROJ-06` empty-row compatibility).
  - `s_valid`, `s_ready`, `s_data [127:0]`: Single `128-bit` (`16 B`) input stream:
    1. **`ACT` phase:** `batch_len` consecutive padded token activations (`43` beats = `688 B` each: `20 × 34 B` `Q8_0` blocks + `8` trailing pad bytes discarded after block `19`). Total activation beats = `batch_len * 43`.
    2. **`WEIGHTS` phase:** `rows` contiguous `680-byte` (`20 × 34 B`) `Q8_0` weight rows padded once at stream end to `16 B` (`expected_w_beats = (rows * 85 + 1) >> 1`). `s_ready` is gated by `w_beats_in < expected_w_beats` so back-to-back stream beats are never over-consumed.
- **Output & Hardware Telemetry Ports:**
  - `m_valid [TOK_LANES-1:0]`: Per-lane output strobe (always-ready sink, matching `PROJ-04`). Inactive tail lanes (`tok_idx >= batch_len`) never assert `m_valid`.
  - `m_row_index [TOK_LANES*32-1:0]`: Global row index `row_base + r`.
  - `m_tok_index [TOK_LANES*6-1:0]`: Prompt token index `0 .. batch_len - 1`.
  - `m_value [TOK_LANES*64-1:0]`: Signed `Q24.40` dot product (`LSB = 2^-40`), bit-identical to `projections.v`.
  - `flags [1:0]`: Sticky OR across active lanes (`flags[0]` = `Q24.40` term/accumulator overflow; `flags[1]` = `NaN`/`Inf` binary16 scale exponent `31`).
  - **Hardware cycle & byte counters:** `rows_done [31:0]`, `outputs_emitted [31:0]`, `beats_in [31:0]`, `act_beats_in [31:0]`, `weight_beats_in [31:0]`, `busy_cycles [31:0]`, `stall_source_cycles [31:0]`, `stall_wbuf_backpressure_cycles [31:0]`, `compute_active_cycles [31:0]`.

### 2.2 Area-Bounded SRAM Organization (XCK26 BRAM/LUTRAM Friendly)
- **Ping-Pong Weight Row Tile (`w_mem`):** `64 × 274`-bit simple-dual-port synchronous RAM (`2` banks × `32` slots, using slots `0..19` per bank; `2.14 KiB` total, **independent of `rows` and `MAX_BATCH`**). Bank `wr_bank` unpacks incoming `34 B` weight blocks from `s_data` while `rd_bank` feeds `1` block/cycle (`II = 1`) into the compute sequencer.
- **Banked Prompt Activation SRAM (`act_mem[0..TOK_LANES-1]`):** Lane `l` stores tokens `grp * TOK_LANES + l` (`(MAX_BATCH / TOK_LANES) * 32` entries × `274` bits; `8.56 KiB` total across all lanes for `MAX_BATCH = 8`, `34.25 KiB` for `MAX_BATCH = 32`). Registered SRAM outputs (`w_rd_reg`, `act_rd_reg`) isolate BRAM `CLK->Q` from `kv_q8_block` multipliers for clean OOC timing.

### 2.3 Cycle-Level Expectations & Honest Bottleneck Physics
For `R` weight rows (`680 B/row` = `42.5` beats/row on one `128-bit` port) and `B` prompt tokens:
- **Repeated Scalar `projections.v` (`B × (B=1)`):** Reads `B * (43 + ceil(42.5 * R))` beats (`~8x` weight DDR traffic at `B = 8`). Even with `0` source stalls, a `16 B/cyc` port delivers one `34 B` block every `2.125` cycles (`42.5` cyc/row, `47.1%` MAC utilization), taking `~42.5 * R * B` cycles; with DDR source stalls (`duty < 1`), weight-fetch stalls multiply by `B`.
- **Weight-Stationary `TOK_LANES = 1` (Same Compute, Same Port):** Reads `43 * B + ceil(42.5 * R)` beats (**`1x` weight bytes**). Replaying `B = 8` tokens from `w_mem` takes `20 * 8 = 160` compute cycles/row (`100%` single-lane MAC utilization) while prefetching row `r + 1` (`42.5` zero-stall cycles, or up to `160` stalled cycles!) hides completely in the ping-pong bank:
  - Expected zero-stall speedup at `B = 8` (`TOK_LANES = 1`): `~340 / 160 = 2.12x` cycle speedup (`7.99x` byte reduction).
  - Expected stalled speedup at `B = 8` (`TOK_LANES = 1`, e.g. `1/3` source duty `~127.5` cyc/row fetch `< 160` cyc compute): `~1020 / 160 = ~6.3x` cycle speedup!
  - At `B = 1` (`TOK_LANES = 1`): `20` compute cyc `< 42.5` fetch cyc $\implies$ **no steady-state speedup (`~1.00x`)** over `projections.v` (honest baseline equivalence).
- **Weight-Stationary `TOK_LANES = 4` vs. `TOK_LANES = 8` (Same Single `128-bit` Port):**
  - `TOK_LANES = 4` at `B = 8`: `2 * 20 = 40` compute cyc/row overlapped with `42.5` port cyc/row $\implies$ port-saturated at `42.5` cyc/row (**`~7.9x` cycle speedup** over `8 × (B=1)`).
  - `TOK_LANES = 8` at `B = 8`: `1 * 20 = 20` compute cyc/row, **still port-limited at `42.5` cyc/row** on a single `128-bit` port $\implies$ **no steady-state gain over `TOK_LANES = 4` at zero stall (`~1.00x`)** unless weight port bandwidth also increases!

---

## 3. Requirements & Verification Mapping

| ID | Requirement | Verification Target |
| --- | --- | --- |
| `FIX3-01` | Shared Gemma prompt fixtures & `Q8_0` weights | Reuse canonical producer fixtures in `../fixtures/{activations.q8, weights.q8, expected.q40le, input.f32le, native.f32le, manifest.json}` (`28` distinct storage-prompt positions × `4096` fused `ffn_gate+ffn_up` rows, `114,688` `Q24.40` values) plus `../../offline-matrix/projections/capture.bin` (`6` distinct short-prompt tokens) and `QKV` (`1536` rows) from pinned `model.gguf` (`e00cf795...`), with zero duplicate model captures. |
| `FIX3-02` | Bit-exact `Q24.40` parity & native CPU float32 tolerance | Every `(row, tok)` `Q24.40` output matches both `fixed_oracle` and `B` repeated runs of `projections.v` **bit-for-bit (`0` mismatches)**; de-scaled `Q24.40 * 2^-40` vs. captured llama.cpp `FP32` satisfies `|err| <= 1e-5 + 1e-5 * |y_cpu|` across all prompt tokens and rows. |
| `FIX3-03` | Fair same-budget (`TOK_LANES=1`) & parallel-lane (`TOK_LANES=4,8`) comparison | Measure exact RTL cycles, accepted beats, weight/activation bytes, stalled cycles (`stall_source_cycles`, `stall_wbuf_backpressure_cycles`), per-position latency (`busy_cycles / B`), and speedup under both zero-stall and identical seeded source-stall sequences (`B=1` vs `B=8`, plus `MAX_BATCH=32` on `B=28,32`). Report zero-gain regimes (`B=1`, `TOK_LANES=8` vs `4` on 1 port) honestly. |
| `FIX3-04` | Batch tails & protocol/arithmetic edge cases | Verify partial batch tails (`B = 6` short prompt and `B = 4` storage tail on `MAX_BATCH = 8`; `B = 28` on `MAX_BATCH = 32`; `B = 1, 3, 5, 7` with `TOK_LANES = 4`), `rows = 0` empty, `rows = 1` & `rows = 7` odd-row `8 B` stream padding, `batch_len = 0` / `batch_len > MAX_BATCH` rejection (`err_cfg = 1`), synchronous mid-run reset recovery, negative/subnormal/zero/special(`exp=31`) FP16 scales, and `Q24.40` overflow flag `flags[0]`. |
| `FIX3-05` | Ready-for-OOC small top, Tcl/params, lint & `RTL_READY` | Clean `verilator --lint-only -Wall` (`0` warnings), `iverilog -g2012 -Wall` (`0` warnings), local Yosys `synth_xilinx -family xcup` resource mapping, OOC timing wrapper `prefill_ws_timing` (`clk`-only scan boundary compatible with `physical.tcl`), `ooc/ooc_timing.tcl` + `ooc/ooc_params.json`, and early `fix3/RTL_READY`. |
