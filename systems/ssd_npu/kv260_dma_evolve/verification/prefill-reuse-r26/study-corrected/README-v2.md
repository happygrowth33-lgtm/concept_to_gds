# R26 study, corrected version (v2)

December 8, 2026, Claude. This replaces the numbers in `README.md`, which is
kept unchanged with `study.py` and `result.json`. Script: `study2.py`.
Result: `result-v2.json`, which records the SHA-256 of every input and of the
three v1 files. Offline only: no Vivado, no board, no simulation run by me.

## What was wrong in v1

1. v1 said no head command is in the R19 positions. It is: op 14 runs at
   positions 5 and 6 in both `full.csv` files, 3,145,792 clocks (1/1) and
   3,145,849 (24/12). v1 used a read-rate bound of 2,785,280 instead, 11% low.
2. v1 took one position's cost for every position and ignored attention
   growth.
3. v1 said reuse needs a second lane set. That is not shown. See "Lane
   cadence" below.
4. v1 said four positions per pass "does not fit". That was a mapped-size
   estimate, not a routed result.

## Answer

With one weight pass shared by two prompt positions, the projected PL-only
prompt-to-final rate over both requests rises by 8.6% to 9.7%, and by at
most 10.0% to 11.3% if every clock of the projection and FFN commands were
shared. Whether that needs extra lanes or can be done inside the existing
ones is open.

All rates are PL command time only at 125 MHz. Host overhead is unmeasured
and not included. None is a board measurement.

## Check of the first seven positions

| Item | 1/1 | 24/12 |
| --- | ---: | ---: |
| Commands per position, 0 / 1–4 / 5–6 | 543 / 542 / 545 | same |
| Extra commands at a head position | one each of op 4, op 5, op 14 | same |
| Head-position extra clocks | 3,155,252 | 3,158,232 |
| Attention slope per position | 10,970 | 10,970 |
| Straight-line fit of body clocks, worst error | 38 | 48 |

- The first head command is at position 5, so the short prompt is 6 tokens.
  `queue-plan.json` gives 28 prompt tokens and 16 expected outputs for the
  storage request.
- The slope agrees with the RTL descriptor: the attention command reads
  1,024 more bytes per position (5,120 at position 0, 10,240 at position 5)
  and takes about 610 more clocks per layer, times 18 layers.
- `position-timing.csv` (the partial 16-output short run, 24/12) covers
  positions 0 to 13. Its spans exceed the R19 command sums by 1,160 to
  2,113 clocks per position, and its head positions grow by 10,978 clocks
  per position with a worst error of 467 from a straight line.

## End to end, one position at a time

A request is P prompt positions then 16 outputs: positions 0 to P+14, with
the head at positions P−1 to P+14, 16 head runs. Each position's clocks are
the observed value where one exists and otherwise the fitted body line plus
the head-position extra.

| Responder | Request | Positions observed / extrapolated | G=1 time | G=1 tok/s | G=2, port model | G=2, ceiling |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 1/1 | short, P=6 | 7 / 14 | 0.963 s | 16.62 | 17.33 (+4.3%) | 17.44 (+5.0%) |
| 1/1 | storage, P=28 | 0 / 43 | 1.590 s | 10.06 | 11.40 (+13.3%) | 11.62 (+15.5%) |
| 1/1 | both | | | 12.53 | 13.75 (+9.7%) | 13.94 (+11.3%) |
| 24/12 | short, P=6 | 14 / 7 | 1.064 s | 15.04 | 15.62 (+3.9%) | 15.71 (+4.5%) |
| 24/12 | storage, P=28 | 0 / 43 | 1.797 s | 8.91 | 9.94 (+11.6%) | 10.11 (+13.5%) |
| 24/12 | both | | | 11.19 | 12.15 (+8.6%) | 12.30 (+10.0%) |

- **Port model:** each pair of prompt positions saves one pass over the
  layer weights at 64 bytes per clock, 1,664,640 clocks.
- **Ceiling:** each pair saves all of one position's op 16 and op 17 clocks
  (1,899,738 or 1,913,418). This cannot be reached, because activation
  load, reductions and result writes stay per position.
- The storage rows are fully extrapolated from the short run. That assumes
  command time does not depend on the data, and that the ring layers have
  not wrapped (the last position is 42, far below 512).
- G=1 is lower than v1 said (12.53 against 13.49 at 1/1), mostly from the
  real head time.

For scale, KHH2 on the board (CPU layers, PL head) measured 10.38 tokens/s
over both requests, host time included. The two are not comparable until
the host overhead of the full NPU is measured.

## Lane cadence: 34-byte block against 16-byte beat

- A Q8_0 block is 34 bytes. A lane receives 16 bytes per clock, so at most
  one block every 2.125 clocks.
- `gemma_q8_exact` accepts one block per clock while feeding a row. So at
  full stream rate its multipliers are busy 47% of the clocks.
- Two positions per block would use 94%. So serial reuse of the same
  multipliers for two positions is possible on the arithmetic count alone.
  It is a hypothesis: it needs a second activation store and a second
  accumulator set per lane, the row tail (drain, three reduction steps,
  output) must not double, and timing has to survive the added muxing.
- Four positions per block would need 188%, so G=4 needs at least a second
  multiplier set per lane whichever way it is built.
- Codex reports an independent single-lane slice going from 3,012 to 2,052
  with serialized prefetch, with real four-port overlap still under test. I
  have not checked that result.

## Options and their cost

| Option | Extra logic | Status |
| --- | --- | --- |
| Serial reuse inside each lane, G=2 | not sized; stores and accumulators, no multipliers | hypothesis |
| Replicate lanes, G=2 | about 32,960 LUT, 168 DSP | Yosys mapping of one lane × 4, unrouted |
| Replicate lanes, G=4 | about 98,880 LUT, 504 DSP | same; fit is a resource estimate pending true integrated routing |

Lane replication is an upper estimate of the cost, not a requirement.

## Unchanged from v1

The dependency findings (no value crosses positions in projection and FFN;
visible key count keeps attention causal; a group must not cross position
511 in the ring layers; the scheduler needs a new command order), the
exactness contract and the list of falsifying experiments stand. One change
to that list: the first experiment is now the serial-reuse lane slice with
two activation stores, compared bit for bit and clock for clock with two
single runs, because it decides whether any area is needed at all.
