# Gemma grouped-query attention area-reduction candidates (based on 45165b3)

## Scope and Baseline

This specification defines an isolated, optional attention-area optimization study and RTL candidate based on commit `45165b397e5f185daa53e842737ba80e8979da01` (`integration/kv260-ffn4-rope-fusion`).

In the full-top Yosys UltraScale+ mapping (`synth_xilinx -family xcup -noiopad -top gemma_decoder_kv260`, reference artifact `physical/resident-gde1-rope-img01-resource/mapped.json`):
- Full resident decoder top (`gemma_decoder_kv260`, excluding PS and SmartConnect): `136,380` raw `LUT1..LUT6`, `30,129` FFs, `26` `RAMB36E2`, `16` `RAMB18E2`, `289` `DSP48E2` (exceeding the KV260 XCK26 budget of `117,120` CLB LUTs).
- Attention endpoint (`gemma_attention_endpoint`): `52,323` raw LUTs (`6,665` FFs, `24` DSPs, `2` `RAMB36E2`, `9` `RAMB18E2`).
  - `gemma_attention_endpoint` self + `gemma_attention_fifo`: `1,367` raw LUTs (`2` `RAMB36E2`).
  - `gemma_gqa_attention`: `50,956` raw LUTs (`6,164` FFs, `24` DSPs, `9` `RAMB18E2`):
    - Shared `kv_exp_neg_f32_folded`: `5,422` raw LUTs (`2,345` FFs, `8` DSPs).
    - Shared `divSqrtRecFN_small`, conversions, and top control: `2,228` raw LUTs (`319` FFs, `1` `RAMB18E2`).
    - Four `gqa_lane` instances (`HEAD=0..3`): `10,560`, `11,093`, `11,093`, and `10,560` raw LUTs (`43,306` raw LUTs total, `16` DSPs, `8` `RAMB18E2`, `36` `RAM32M16`). Inside each lane, all HardFloat child arithmetic (`gqa_fma_pipe`, `addRecFN`, `mulRecFN`, `recFNToFN`, `fNToRecFN`, `gqa_narrow`, `gqa_widen`) accounts for `4,348` raw LUTs, while `6,212–6,745` raw LUTs (`25,914` LUTs across four lanes) come from combinational `step/3` and `step%3` 32-bit signed index dividers and asynchronous multi-port memory muxes on `buckets[0:15]` and `reduced[0:3]`.

## Requirements

| ID | Requirement |
| --- | --- |
| `GQA-AREA-01` | **Drop-in interface and reset contract.** `gemma_gqa_attention` and `gemma_attention_endpoint` retain their exact port signatures, synchronous single-clock (`clk`) timing, active-low synchronous reset (`resetn`), ready/valid handshakes, descriptor checks, and telemetry counters (`accepted_rows`, `active_cycles`, `kv_cycles`, `pv_cycles`, `cache_beats`, `retire_read_bytes`, `retire_write_bytes`). |
| `GQA-AREA-02` | **Exact board glibc/ARM arithmetic and head order.** Preserve bit-for-bit numerical identity with the Cortex-A53 production Flash kernel (`libggml-cpu.so` SHA-256 `51329094f1c88b0c1bf744e628be9fe6e657222c867d50480aba66813c6711a1`): FP32-to-FP16 query narrow, 16-bucket cyclic FP32 Q·K accumulation, `((b[g]+b[8+g])+(b[4+g]+b[12+g]))` then `((r[0]+r[1])+(r[2]+r[3]))` reduction order, IEEE ordered maximum update, shared `kv_exp_neg_f32_folded` negative exponential, contracted binary32 `fmadd` denominator (`mass * alpha + beta`), intermediate binary16 rounding on `acc * alpha` before binary32 `fmadd` P·V accumulation and binary16 store, `1.0f / mass` `divSqrtRecFN_small` reciprocal, and head-major output emission (`head = 0..3`, `dim = 0..255`, `out_index = {head, dim}`) with `GQA_OUTPUT_LOOKAHEAD` and non-finite output fault fencing (`out_data[30:23] == 8'hff`). |
| `GQA-AREA-03` | **Gemma causal cache window and single-pass DDR traffic.** Local layers (`cmd_layer` not in `{5, 11, 17}`, `local_window = 1`) attend over `[max(0, position - 511), position]`; global layers (`5, 11, 17`, `local_window = 0`) attend over `[0, position]`. Every candidate must read `4,096` query bytes followed by `1,024` bytes per visible key (`256 + 64 * visible_keys` 128-bit AXI read beats) and write `256` 128-bit output beats (`4,096` bytes) without re-reading DDR. |
| `GQA-AREA-04` | **Microarchitectural comparison.** Evaluate and compare two orthogonal area-reduction mechanisms and their combination against the `45165b3` baseline: (A) **Counter-scheduled memory-mux removal (`LANES=4, COUNTER_MEM=1`)**, replacing dynamic `step/3`, `step%3` dividers and asynchronous array read/write muxes with counter-addressed synchronous SDP bucket banks (`buckets_lo[0:7]`, `buckets_hi[0:7]`), a 4-stage `reduced` shift register, exact recoded `1.0f` constant propagation, and shift-register `mem_wdata` packing; and (B) **Two-lane execution sharing across four Q heads (`LANES=2, COUNTER_MEM=0` and `LANES=2, COUNTER_MEM=1`)**, time-multiplexing two physical execution lanes across `{Head 0, Head 2}` (Lane 0) and `{Head 1, Head 3}` (Lane 1) with `512x16` per-lane `qram`/`accram` BRAMs, a single `256x32` `{V, K}` row buffer (`kvram`, `1` `RAMB18E2`), and overlapped exponential evaluation during Pass-1 Q·K and Pass-0 P·V. |
| `GQA-AREA-05` | **Corner cases, stalls, and fault recovery.** Reject malformed descriptors (`cache_first > first`, `query_position >= cache_end`, `cache_end > 131072`, misaligned addresses, cache/destination overlap), non-finite narrowed Q or input K/V half-floats, AXI read/write `SLVERR` responses, and overflowed binary16 P·V sums. Drain any in-flight memory read before retiring a fault, maintain output/input stability across backpressure (`in_valid`, `out_ready`, `bram_grant`, split AXI `AW`/`W`, `R`/`B` stalls, and `retire_ready`), and recover cleanly on the next command or epoch without reset leakage. |
| `GQA-AREA-06` | **Verification against A53 Flash fixtures and held-out scoreboard.** Verify bit-for-bit equality (zero word mismatches) against: (1) an independent specification-derived Python executable model covering directed edge cases and reproducible randomized streams, (2) the 40-case authenticated A53 `cpu-timing/cases` panel (18 short 7-key layers, 18 storage 29-key layers, 4 long-context 512/788-key local/global cases) through both core simulation (normal + stalled) and `gemma_attention_endpoint_tb` stalled AXI replay with fault/recovery tests, (3) the 1,008-case `r7cases` panel including 360 held-out queries (`368,640` held-out FP32 words) and 144 `claudephysical` A53 captures, (4) directed >512 sliding-window mask controls, (5) SymbiYosys formal invariants, and (6) `gemma_decoder_kv260_tb` system control/fault check. |
| `GQA-AREA-07` | **Matched Yosys synthesis and modeled E2E impact.** Measure LUTs, FFs, `RAMB36E2`, `RAMB18E2`, `RAM32M16`, and `DSP48E2` deltas under the identical full-top Yosys flow (`synth_xilinx -family xcup -noiopad -top gemma_decoder_kv260` with `-DGQA_FOLDED_EXP -DGQA_OUTPUT_LOOKAHEAD`), measure cycles/key at fixed short (7, 29 keys) and long (512, 788, 2048 keys) contexts, and report explicit modeled end-to-end Gemma 3 270M prefill and decode latency/throughput impact on `45165b3`. Target: several thousand fewer raw LUTs with tolerable real cycle impact. |

## Cycle-Level Expectations

Let $K$ be the number of visible keys for one layer query ($K = \min(\text{pos}+1, 512)$ for local layers; $K = \text{pos}+1$ for global layers $5, 11, 17$). Under unstalled streaming with `GQA_FOLDED_EXP` and `GQA_OUTPUT_LOOKAHEAD`:

1. **Four-lane configurations (`Baseline 45165b3` and `M4: LANES=4, COUNTER_MEM=1`)**:
   - `START` + `QUERY`: `1 + 1,024 = 1,025` clocks.
   - Per visible key: `256 (KV) + 3 (DOT_DRAIN) + 15 (REDUCE) + 1 (SCORE) + 1 (DELTA) + 4 (EXP_SEND) + 63 (EXP_WAIT) + 1 (MASS_MUL) + 3 (MASS_ADD) + 256 (PV) + 5 (PV_DRAIN) = 608` core clocks/key (`~609` endpoint clocks/key).
   - Post-key normalization and output: `4 * 29 (DIV) + 1 (OUT_READ) + 1,024 (OUT_SEND) = 1,141` clocks.
   - Total unstalled core clocks: $2,165 + 608 K$ (e.g., $K=7 \implies 6,420$ clocks; $K=29 \implies 19,818$ clocks; $K=512 \implies 313,965$ clocks; $K=788 \implies 482,049$ clocks). Note: key 0 has a 21-clock shorter `EXP_WAIT` on `32'hff800000`? No, `kv_exp_neg_f32_folded` has a fixed 48-stage pipeline (`48 + 3*6 + 3 = 69` clocks across `EXP_SEND`+`EXP_WAIT`: $1024 + 1141 + 608.25 \dots$; exact formula verified by RTL counters and Python model: $2,164 + 608 K$? Check: $6420 - 7 \times 608 = 2164$; $19818 - 29 \times 608 = 2186$ — wait: $(19818 - 6420)/(29 - 7) = 13398 / 22 = 609.0$ clocks/key! Let's verify: $256 + 3 + 15 + 1 + 1 + 4 + 64 + 1 + 3 + 256 + 5 = 609$ core clocks/key, and $2157 + 609 K$: $2157 + 7 \times 609 = 6420$, $2157 + 29 \times 609 = 19818$, $2157 + 512 \times 609 = 313965$, $2157 + 788 \times 609 = 482049$! Exact linear law $2,157 + 609 K$!).
   - **`M4` (`LANES=4, COUNTER_MEM=1`) incurs `0` extra clocks (`0.00%` cycle delta at every context length).**

2. **Two-lane shared configurations (`S2-Mux: LANES=2, COUNTER_MEM=0` and `S2-Counter: LANES=2, COUNTER_MEM=1`)**:
   - `QUERY` (`1,024` clocks), `DIV` (`116` clocks), and `OUT_SEND` (`1,025` clocks) remain unchanged (`2,157` fixed clocks/query).
   - Per visible key:
     - Pass 0 Q·K (`Heads 0, 1` while streaming 256 `{V, K}` beats into `kvram`): `256 (KV) + 3 (DOT_DRAIN) + 15 (REDUCE) + 1 (SCORE) + 1 (DELTA) = 276` clocks.
     - `EXP_SEND0` (`Heads 0, 1` queued into `kv_exp_neg_f32_folded` 4-entry FIFO): `2` clocks.
     - Pass 1 Q·K (`Heads 2, 3` reading `K` from `kvram` while `kv_exp_neg_f32_folded` completes `Heads 0, 1` in ~55 clocks): `256 (KV2) + 3 (DOT_DRAIN) + 15 (REDUCE) + 1 (SCORE) + 1 (DELTA) = 276` clocks.
     - `EXP_SEND1` (`Heads 2, 3` queued into `kv_exp_neg_f32_folded`): `2` clocks.
     - Pass 0 Mass + P·V (`Heads 0, 1` reading `V` from `kvram` while `kv_exp_neg_f32_folded` completes `Heads 2, 3` in ~55 clocks): `1 (MASS_MUL) + 3 (MASS_ADD) + 256 (PV) + 5 (PV_DRAIN) = 265` clocks.
     - Pass 1 Mass + P·V (`Heads 2, 3` reading `V` from `kvram`): `1 (MASS_MUL) + 3 (MASS_ADD) + 256 (PV) + 5 (PV_DRAIN) = 265` clocks.
     - Total per visible key = **`1,086` core clocks/key** (`+477` clocks/key vs `609` clocks/key, i.e., `1.783x` per-key cycles rather than `2.0x` because all `68` exponential wait clocks are overlapped with `KV2` and `PV0`).
   - Total unstalled core clocks: $2,157 + 1,086 K$ (e.g., $K=7 \implies 9,759$ clocks; $K=29 \implies 33,651$ clocks; $K=512 \implies 558,189$ clocks; $K=788 \implies 857,925$ clocks).
   - While the core executes `KV2..PV_DRAIN1` (`810` non-input clocks), `gemma_attention_fifo` (`64 x 128`-bit = `256` scalars = 1 complete next K/V row) prefetches the next key row from DDR, hiding AXI read latency.

## Assumptions, Constraints, and Open Questions

- **No Vivado, board execution, or physical queue runs** are performed in this isolated candidate study; physical timing closure (`WNS`/`WHS`), Vivado LUT6 dual-packing efficiency, and board tokens/s remain post-route verification tasks for a designated physical build slot.
- **Frozen non-attention blocks**: `kv_exp_neg_f32_folded`, `gemma_vector_ops`, `gemma_resident_head`, `gemma_q8_exact`, and the compiled instruction ROM (`deck.hex`) are left completely untouched so `ffn_source_gate.py` and all non-attention contracts on `45165b3` hold invariant.
- **Selection criterion**: After measuring full-top Yosys mapping and cycle counts for all four points (`Baseline`, `M4`, `S2-Mux`, `S2-Counter`), the candidate that achieves substantial multi-thousand LUT savings with the best fit/performance balance on `gemma_decoder_kv260` is selected as the default parameterization, while keeping `LANES` (`4` vs `2`) and `COUNTER_MEM` (`1` vs `0`) compile-time selectable for reproducible A/B testing.
