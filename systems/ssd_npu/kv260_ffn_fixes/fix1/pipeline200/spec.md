# FFN-FIX1 pipeline200: optional 200 MHz fallback

Written December 7, 2026, before the RTL. Optional variant of FIX1 revision 1.
Revision 1 in `../rtl` is not edited. No Vivado and no board run here.

## Path being split

Routed FIX1 revision 1 (`ffn-fixes/physical/ffn-bist-fix1-125/out`), kernel
paths re-timed on the same route:

| Clock | Setup slack | Hold slack |
| --- | ---: | ---: |
| 125 MHz | +2.727 ns | +0.010 ns |
| 175 MHz | +0.441 ns | +0.010 ns |
| 200 MHz | −0.273 ns | +0.010 ns |

Worst path at 200 MHz: `sum_reg` → `prod_reg[43]`, 5.106 ns, 12 logic levels
(six CARRY8). It is stage 5 of the engine: the 21-bit signed block sum times
the 22-bit scale mantissa product, built in fabric, then a 44-bit negate and a
sign mux, all in one clock. The multiplier output arrives 3.8 ns after the
source clock edge and the negate and mux take the rest. The three reported
paths all end in `prod_reg`.

## Requirements

| ID | Requirement |
| --- | --- |
| P200-01 | Top, ports, stream format and all files other than `projections.v` are byte-identical to FIX1 revision 1. |
| P200-02 | Stage 5 becomes three stages. 5a: two partial products, block sum × mantissa bits 10:0 and block sum × mantissa bits 21:11. 5b: their sum with the high part shifted left 11. 5c: negate and sign select into the existing `prod` register. |
| P200-03 | The value loaded into `prod` is the same integer as before for every input, so the Q24.40 row value and both flags are unchanged. `prod_expo`, `prod_last`, `prod_special` and validity are delayed by the same two stages. |
| P200-04 | Row order, `m_index`, `rows_done`, `beats_in`, `busy` and the one-cycle `done` are unchanged. `done` waits for the two new stages. |
| P200-05 | One block per clock through the new stages, no backpressure, so steady throughput is unchanged. A command takes two clocks longer. |
| P200-06 | Back-to-back commands with a source that never idles still pass. |

## Why this split

A 21 × 22 multiply does not fit one DSP48E2 (27 × 18), and Vivado built it
from LUTs and carry chains. Registering only between the multiply and the
negate would leave about 4 ns in the multiply stage at this placement. Two
21 × 11 partial products are shallower, and the add and the negate each get
their own clock. Exactness: with `m = hi × 2^11 + lo`, `s × m = (s × hi) × 2^11
+ s × lo` in integers, and no intermediate is truncated (33-bit partial
products, 44-bit sum).

## Not changed, and unknown

- The alignment shift (stage 6) and the accumulator (stage 7) are untouched.
  The report lists only `prod_reg` endpoints, so the next limit is unknown.
- Timing of this variant is not measured.

## Verification map

Run locally on December 7, 2026.

| ID | Evidence | Result |
| --- | --- | --- |
| P200-01 | `cmp` of four files against `../rtl`; original `parallel_tb.sv` | pass |
| P200-02 | `make_engine.py`, `rtl/projections.v` | by construction |
| P200-03 | `tb/split_tb.sv` (2,000,128 cases); `replay.py` 45,064 rows equal original RTL and oracle; flags zero in all runs | pass |
| P200-04 | `replay.py` beat and row counts; protocol properties bounded and by induction | pass |
| P200-05 | Cycle counts: +2 per command with rows, 0 for the zero-row command | pass |
| P200-06 | `multi.py`, four modes | pass |

Remaining gap: no placed or routed timing for this variant.
