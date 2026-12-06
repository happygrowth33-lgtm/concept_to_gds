# FFN-FIX3-20261207: Area-Bounded Weight-Stationary Prefill Q8_0 RTL

## Scope & Architecture
- **Synthesizable RTL (`rtl/prefill_ws_proj.v`):** Loads `batch_len` (`1 .. MAX_BATCH`, default `8`, optional `32`) distinct 640-element `Q8_0` prompt activations (`43 × 16 B` beats/token) into banked activation SRAM, then streams `rows` 640-element `Q8_0` weight rows (`20 × 34 B = 680 B/row`) **once** into a bounded 2-row ping-pong weight tile SRAM (`64 × 274b = 2.14 KiB`), replaying all `batch_len` prompt positions through exact signed `Q24.40` (`LSB = 2^-40`) lanes (`rtl/prefill_ws_q40_lane.v`, `rtl/kv_q8_block.v`).
- **Fixtures reused (`../fixtures/`):** Reuses canonical 28-position storage-prompt prefill fixtures (`activations.q8`, `weights.q8` `[4096, 680]` gate+up, `expected.q40le` `[28, 4096]`, `native.f32le`) plus `../../offline-matrix/projections/capture.bin` (`6`-token short prompt) with zero duplicate model captures, zero roofline extrapolations, and zero inferred whole-model `tok/s`.
- **OOC handoff (`RTL_READY`, `ooc_rtl/`, `ooc/ooc_timing.tcl`, `ooc/ooc_params.json`):** `prefill_ws_timing` (`clk`-only scan boundary, instance `dut`) is ready for Vivado OOC characterization on `xck26-sfvc784-2LV-c` (`TOK_LANES=1` and `TOK_LANES=4`).

## Measured RTL Results (`4,096` FFN `gate+up` Rows, `B = 8` Distinct Positions `0..7`, `32,768` Verified Outputs)

| Configuration (`1 × 128-bit` input port) | Input Bytes | `0%`-Stall Cycles (`cyc/pos`) | Speedup (`0%` Stall) | `25%`-Duty Stalled Cycles (`cyc/pos`) | Speedup (`25%` Duty) | `Q24.40` Mismatches |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `8 × projections.v` (`B = 1` repeated) | `22,287,744` | `1,393,072` (`174,134`) | `1.0000x` | `5,562,968` (`695,371`) | `1.0000x` | `0` |
| `prefill_ws_proj` (`TOK_LANES = 1`, **same budget**) | **`2,790,784`** (`7.99x` less) | **`655,766`** (`81,971`) | **`2.1243x`** | **`725,512`** (`90,689`) | **`7.6676x`** | `0` |
| `prefill_ws_proj` (`TOK_LANES = 4`, parallel MAC) | **`2,790,784`** (`7.99x` less) | **`174,483`** (`21,810`) | **`7.9840x`** | **`696,503`** (`87,063`) | **`7.9870x`** | `0` |
| `prefill_ws_proj` (`TOK_LANES = 8`, 1-port bound) | **`2,790,784`** (`7.99x` less) | **`174,463`** (`21,808`) | **`7.9849x`** (`1.0001x` vs `L4`) | `696,499` (`87,062`) | `7.9870x` | `0` |

- **Honest zero-gain regimes:** At `B = 1`, `prefill_ws_proj (TOK_LANES = 1)` measures **`0.9999x`** vs. `projections.v` (no gain without multi-token reuse). On one `128-bit` (`16 B/cyc`) port, `TOK_LANES = 8` measures **`1.0001x`** vs. `TOK_LANES = 4` because delivering `680 B/row` takes `42.5` port cycles (`>= 40` compute cycles at `L4`).
- **Batch tails & `MAX_BATCH = 32`:** Verified `B = 6` short prompt (`24,576` FFN + `9,216` QKV outputs; `2.12x` at `L1`, `5.99x` at `L4`), `28`-token storage prompt tiled as `3×8 + 1×4` (`MAX_BATCH = 8, L4`: `6.99x` cycle speedup, `6.99x` byte reduction) and single-launch `B = 28` (`MAX_BATCH = 32, L4`: `114,688` outputs, `8.48x` cycle speedup, `27.81x` byte reduction), plus Icarus Verilog edge/flag/reset/simulator-parity checks.
- **Local Yosys `xcup` primitive mapping:** Baseline `projections.v` (`2,948` LUT, `2,413` FF, `35` `DSP48E2`, `0` BRAM) vs. `TOK_LANES = 1` (`4,140` LUT, `3,253` FF, `37` `DSP48E2`, `4` BRAM) vs. `TOK_LANES = 4` (`7,499` LUT, `9,133` FF, `142` `DSP48E2`).

## Reproducible Commands

```sh
python3 build/kv260-max-campaign/ffn-fixes/fix3/run_fix3.py
python3 build/kv260-max-campaign/ffn-fixes/fix3/verify_fix3.py -v
shasum -a 256 -c build/kv260-max-campaign/ffn-fixes/fix3/SHA256SUMS
```
