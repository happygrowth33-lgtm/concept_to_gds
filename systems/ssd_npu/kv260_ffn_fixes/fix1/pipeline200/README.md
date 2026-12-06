# FFN-FIX1 pipeline200: optional 200 MHz fallback

Revision 1, December 7, 2026. Use only if the true 200 MHz route of FIX1
revision 1 misses. Simulated and logic-mapped locally. **No Vivado run:
timing of this variant is not measured.** Hashes are in `RTL_READY`. FIX1
revision 1 in `../rtl` is unchanged and its `../RTL_READY` hashes still verify.

## Change

Only `rtl/projections.v` differs from revision 1 (the other four files are
byte-identical). The path `sum_reg` → `prod_reg[43]` (5.106 ns, 12 levels,
−0.273 ns at 200 MHz on the 125 MHz route) was one clock containing a
21 × 22 fabric multiply, a 44-bit negate and a mux. It is now three clocks:

| Stage | Content |
| --- | --- |
| 5a | block sum × mantissa bits 10:0, and block sum × mantissa bits 21:11 |
| 5b | low product + (high product << 11) |
| 5c | negate and sign select into the existing `prod` register |

The value loaded into `prod` is the same integer. Stages 6 to 8 are untouched.

## Results

| Check | Result |
| --- | --- |
| Split product against the one-clock expression, 2,000,128 cases | pass |
| 10 single-engine fixtures (Icarus), 12 parallel runs (Verilator), original testbenches and stall seeds | pass |
| Rows compared with original RTL outputs and the oracle | 45,064, 0 mismatches |
| Accepted beats and bytes | equal to revision 1 in all 22 runs |
| 40 commands back to back, source never idle, 4 modes | pass |
| Protocol properties, bounded and induction | pass |

Cycles: every command with at least one row takes 2 clocks more than
revision 1. The zero-row command is unchanged at 46. Throughput is unchanged:
one block per clock, no backpressure.

| Layer 0 workload | Engines | Original | FIX1 rev 1 | pipeline200 |
| --- | ---: | ---: | ---: | ---: |
| Gate+up, no stall | 4 | 43,574 | 43,574 | 43,576 |
| Gate+up, seeded stalls | 4 | 58,433 | 58,433 | 58,435 |
| Q/K/V, no stall | 4 | 16,374 | 16,374 | 16,376 |
| Q/K/V, seeded stalls | 4 | 21,955 | 21,955 | 21,957 |

Yosys UltraScale+ mapping, four engines (estimate):

| RTL | DSP48E2 | LUT cells | Flip-flops |
| --- | ---: | ---: | ---: |
| FIX1 rev 1 | 140 | 8,408 | 11,741 |
| pipeline200 | 140 | 8,437 | 12,129 |

Yosys places this multiply in DSP blocks. Vivado built it from LUTs and carry
chains in the routed revision 1, so the Vivado area change will differ.

## Limits

- The gain is an expectation from the path structure, not a measurement.
- The report lists only `prod_reg` endpoints. The alignment shift and the
  accumulator are untouched and may be the next limit.
- Same fixtures as revision 1: one layer, one decode step.

## Reproduce

```sh
python3 make_engine.py          # from ../rtl/projections.v
/usr/bin/python3 replay.py && /usr/bin/python3 multi.py
yosys -Q -s evidence/protocol.ys && yosys -Q -s evidence/induction.ys
python3 map.py
```

All run counts: `summary.json`. Requirements: `spec.md`.
