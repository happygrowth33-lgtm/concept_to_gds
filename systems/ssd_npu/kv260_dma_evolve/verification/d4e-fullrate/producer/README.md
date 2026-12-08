# D4e at full stream rate: matched head comparison on the R39 absolute bench

December 8, 2026, Claude. Simulation only (Verilator, R39 absolute-time AXI
responder). No Vivado, no board, no physical queue. R39 and img03 were read
and copied, not edited. **200 MHz is not achieved by anything here**: the
clock columns are simulation settings, and no variant has been routed.

Scripts: `make_tree.sh` (copy the bench, substitute modules), `run_slice.sh`,
`summary.py`. Results: `results/<variant>/*.json` with the source pins
(`TREE-SHA256`, `R39-COMMIT`) beside them, and `summary.json`.

## Answer

- All four variants produce the same output bytes and the same ordered
  per-port traffic as the unmodified head, on the real 4,096-row op 14, a
  real op 16 and a real op 17.
- **Tier 1** (legality stage, bridge p2, registered unpacker, original
  `gemma_q8_exact`) costs 16 ns on op 14 and op 16 and about 1.15 µs on the
  op 17 at 200 MHz. That is about 22 µs per decode position, not per request.
- **`gemma_q8_exact_p2`** costs about 10% whenever the head is the limit
  (12 GB/s; also half of that at 9 GB/s and 166.667 MHz) and nothing when
  memory is the limit. It needs about 10% more clock frequency to break
  even: 221 MHz to match the original at 200 MHz, 184 MHz to match the
  original at 166.667 MHz.

## Setup

| Item | Value |
| --- | --- |
| Bench | `head-axi-absolute-r39`, copied at `4bedfcb`. The later public commit `8f8311a` changes only the spec text, `absolute_collect.py` and archived results |
| Responder | first R 192 ns after AR, B 96 ns after AW and last W, one shared rate for all channels |
| Rates | 6, 9, 12 GB/s |
| Head clock | 166.667 and 200 MHz; 182, 222 and 250 MHz added for the break-even question only |
| Workload | scope `matrix`: op 14 over the first 4,096 real rows, `op16-blk.0.attn_q.weight`, and op 17 `L10-decode-0` |
| Inputs | the frozen `projections.bin`, `head.bin` and FFN fixtures; hashes are checked by the bench itself. `head.bin` is memory-mapped by the bench |
| Process | one low-priority process at a time, one build per variant in a fresh root |

| Variant | Substituted |
| --- | --- |
| `orig` | nothing |
| `tier1` | `gemma_resident_head_legal2`, `gemma_ffn_bridge_p2`, `pfl_fused_input_fast_r` |
| `q8p2` | `gemma_q8_exact_p2` only |
| `full` | all four |

Checks that the binaries are what they say:

- `orig` reproduces the published R39 runs exactly: elapsed time and every
  per-port counter, for the four cases the R39 run directory holds.
- `results/<variant>/TREE-SHA256` lists every source file of the build. The
  substituted files differ from `orig` and are the `head200-ready` files
  with only the module name changed back.
- The Verilated model of `q8p2` contains the new signal names (`int4`,
  `term5`, `RED_PAIRS_B`); the model of `orig` does not.

## Equality

- One witness hash for all 30 runs of the 4,096-row workload across the
  four variants: `6a17f53c8c4b944a…`. It is the same hash as the published
  R39 runs. The witness holds, per command, the ordered list of read and
  write bursts on each port (address and length) and the result bytes.
- Per-port AR, R, AW, W and B counts are equal across variants, clocks and
  rates for every command.
- The bench compares result bytes with the native A53 values and the op 14
  token with an independently scored one, and ends in `PASS` in every run.

## Elapsed time, microseconds

Command accept to first visible retirement, as the bench defines it.

| Command | Rate | Clock | orig | tier1 | q8p2 | full |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| op 14, 4,096 rows | 12 | 166.667 | 295.800 | 295.816 | 326.520 | 326.536 |
| | 12 | 200 | 246.608 | 246.624 | 272.208 | 272.224 |
| | 9 | 166.667 | 310.392 | 310.408 | 326.568 | 326.584 |
| | 9 | 200 | 310.336 | 310.344 | 310.360 | 310.376 |
| | 6 | 166.667 | 465.128 | 465.152 | 465.160 | 465.176 |
| | 6 | 200 | 465.072 | 465.088 | 465.096 | 465.112 |
| op 16, attn_q | 12 | 166.667 | 80.760 | 80.776 | 88.440 | 88.456 |
| | 12 | 200 | 67.704 | 67.720 | 74.104 | 74.120 |
| | 9 | 166.667 | 84.432 | 84.448 | 88.488 | 88.504 |
| | 9 | 200 | 83.648 | 83.664 | 83.672 | 83.688 |
| | 6 | 166.667 | 123.112 | 123.128 | 123.144 | 123.160 |
| | 6 | 200 | 122.336 | 122.344 | 122.360 | 122.376 |
| op 17, L10 | 12 | 166.667 | 442.400 | 443.776 | 477.920 | 479.296 |
| | 12 | 200 | 372.320 | 373.472 | 398.680 | 399.832 |
| | 9 | 166.667 | 476.432 | 477.816 | 492.656 | 494.032 |
| | 9 | 200 | 474.744 | 475.888 | 474.816 | 475.968 |
| | 6 | 166.667 | 708.544 | 709.928 | 708.640 | 710.016 |
| | 6 | 200 | 706.832 | 707.984 | 706.912 | 708.064 |

## Tier 1 against the original

| | 166.667 MHz | 200 MHz |
| --- | ---: | ---: |
| op 14 | +16 to +24 ns | +8 to +16 ns |
| op 16 | +16 ns | +8 to +16 ns |
| op 17 | +1.376 to +1.384 µs (about 230 head clocks) | +1.144 to +1.152 µs (about 230 head clocks) |

The op 17 cost does not depend on the memory rate. It agrees with the R32
figure of +225 clocks per successful op 17 at 24/12.

**The "<0.03 ms for the entire request" figure does not hold for a
request.** A lower-bound counterexample from these measurements: one decode
position has 18 op 17 commands. If each costs what L10 costs, that is
18 × 1.152 µs = 20.7 µs at 200 MHz, plus 72 op 16 at 16 ns. So:

| | 166.667 MHz | 200 MHz |
| --- | ---: | ---: |
| One decode position | 25.9 to 26.1 µs | 21.3 to 21.9 µs |
| 6 prompt + 16 output tokens (21 positions) | about 0.55 ms | about 0.46 ms |
| 28 prompt + 16 output tokens (43 positions) | about 1.12 ms | about 0.94 ms |

So 0.03 ms is right as an order of magnitude for one position and wrong by
15 to 37 times for a request. Assumptions, stated: every op 17 costs the
same as the one measured (layer 10, decode position 0); the bridge skips
the code phase for all-zero blocks, so other layers can differ; op 16 is
taken as 16 ns for all four projection shapes from one measured shape; the
head adds 16 ns per output token. Only one op 17 was measured. Against a
position of about 26 ms (R19 at 125 MHz) the Tier 1 cost is under 0.1%.

## `gemma_q8_exact_p2` (full against Tier 1)

| Rate | Clock | op 14 | op 16 | op 17 |
| ---: | ---: | ---: | ---: | ---: |
| 12 | 166.667 | +10.4% | +9.5% | +8.0% |
| 12 | 200 | +10.4% | +9.5% | +7.1% |
| 9 | 166.667 | +5.2% | +4.8% | +3.4% |
| 9 | 200 | 0.0% | 0.0% | 0.0% |
| 6 | both | 0.0% | 0.0% | 0.0% |

The cost is the five extra clocks per row while the module takes no block.
It shows only where the head, not the memory, sets the pace.

Break-even at 12 GB/s, by interpolation between measured clock points:

| Command | To match the original at 166.667 MHz | To match the original at 200 MHz |
| --- | ---: | ---: |
| op 14 | 184.0 MHz (+10.4%) | 220.8 MHz (+10.4%) |
| op 16 | 183.0 MHz (+9.8%) | 219.5 MHz (+9.8%) |
| op 17 | 180.1 MHz (+8.1%) | 220.2 MHz (+10.1%) |

At 250 MHz and 12 GB/s all variants are equal again (memory-limited). So
`gemma_q8_exact_p2` pays only if the original cannot close a clock that
p2 can exceed by more than about 10%. At 9 GB/s or less and 200 MHz it
costs nothing and gains nothing in time.

## Full vocabulary, 262,144 rows, 200 MHz

Run after the R39 slot was released, one process at a time.

| Rate | Original (published R39) | `q8p2` | Difference | Token | Witness |
| ---: | ---: | ---: | ---: | --- | --- |
| 12 GB/s | 15.729488 ms | 17.367888 ms | +10.42% | 67689 both | same (`7891a61f460041e5…`) |
| 6 GB/s | 29.710512 ms | 29.710536 ms | +0.0001% | 67689 both | same |

The original was not rebuilt for this size; its figures and hashes are
from the R39 run directory.

## Limits

- Simulation with a modelled memory. The rate, the 192 ns and the 96 ns are
  the bench's contract, not measurements of this board.
- No variant is routed. Whether any of them closes 166.667 or 200 MHz is
  not known, so no frequency here is achieved, and the break-even table
  says only how much faster p2 would have to run.
- One op 16 shape and one op 17 were measured. The real scheduler run
  (`absolute_scheduled_run.py`) and Tier 1 at full vocabulary were not run.
- Break-even values are linear interpolation between 166.667, 182, 200,
  222 and 250 MHz points with different clock phases.
- Build trees and Verilator objects were in a scratch directory and are
  removed; `make_tree.sh` rebuilds them from R39 and `head200-ready`.
