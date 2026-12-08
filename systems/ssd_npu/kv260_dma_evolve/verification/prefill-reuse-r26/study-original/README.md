# R26 study: reuse weight streams across prompt positions (layer-major prefill)

December 8, 2026, Claude. Offline calculation and RTL reading only. No Vivado,
no board, no full-system simulation. Frozen files were read, not changed.
Script: `study.py`. Result: `result.json`. Lane size: `lane-yosys.json`.

## Answer

Yes in principle, and the numbers stay exact, but the gain is bought with
extra dot-product lanes, not with saved memory traffic, and it is modest for
these requests. With one extra lane set (two prompt positions per weight
pass) the projected prompt-to-final rate over the 6-token and 28-token
requests rises by 9% to 11%. The extra lane set maps to about 33,000 LUTs and
168 DSPs, 28% of the device's LUTs. Four positions per pass needs about
99,000 more LUTs and does not fit.

All rates below are projections from simulated command cycles. None is a
board measurement of the full NPU.

## Why reuse alone gives nothing

In R19 the projection and FFN commands (ops 16 and 17) take 1,899,738 clocks
per position with the ideal responder. Passing the 106.5 MB of layer weights
through four ports at 16 bytes per clock takes at least 1,664,640 clocks. So
these commands already run at 88% of the port limit, and each lane consumes
one weight beat per clock. Reading a weight beat once and using it for two
positions needs two lanes working on it in the same clock. If the same four
lanes took the positions in turn, the stream would run at half speed and the
time would not change. The KHH2 receipt shows the memory can supply more
(12.0 GB/s at 200 MHz, per AGY's note; I did not re-derive it), so memory
traffic is not what limits prefill at 125 MHz.

## Projection

Model: a group of G positions shares one pass over the weights
(1,664,640 clocks). Everything else stays per position: the measured
overhead inside ops 16 and 17 (235,098 clocks: activation load, reductions,
GEGLU, result write) and all local commands (1,340,612 clocks). A decode step
is one position plus the head, with the head at its read-rate lower bound
(178.26 MB at 64 bytes per clock, 22.3 ms). Requests: 6 or 28 prompt tokens,
16 output tokens. Clock 125 MHz.

| Responder | G | Short prefill | Storage prefill | Short tok/s | Storage tok/s | Both tok/s | Gain |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ideal 1/1 | 1 | 155.5 ms | 725.8 ms | 17.76 | 10.88 | 13.49 | reference |
| ideal 1/1 | 2 | 115.6 ms | 539.4 ms | 18.58 | 12.45 | 14.91 | +10.6% |
| ideal 1/1 | 4 | 102.3 ms | 446.2 ms | 18.88 | 13.43 | 15.69 | +16.3% |
| delayed 24/12 | 1 | 184.3 ms | 860.0 ms | 15.98 | 9.54 | 11.95 | reference |
| delayed 24/12 | 2 | 144.3 ms | 673.6 ms | 16.64 | 10.73 | 13.05 | +9.2% |
| delayed 24/12 | 4 | 131.0 ms | 580.3 ms | 16.87 | 11.45 | 13.64 | +14.2% |

Reading the table:

- The gain is in the storage request (+12.5% to +14.5% at G=2). The short
  request gains 4% to 5%, because 15 decode steps dominate it.
- These are upper bounds for the idea. The model gives the shared pass at
  the port limit and ignores the scheduling cost of a new command order.
- The G=1 rows are optimistic for the full NPU itself: the head is at its
  lower bound, and attention cost grows by about 11,000 clocks per later
  position, which the model ignores.
- After reuse, local commands are the larger part of a position (41% of the
  clocks today, more after). Reducing them helps every position, decode
  included, and needs no extra lanes. The write coalescer and read lines
  act there.

Measured reference for scale (KHH2 on the board: layers and prefill on the
CPU, head in PL): prefill 0.237 s short and 1.018 s storage, decode
16.42 tokens/s, both prompts 10.38 tokens/s (`board/khh2/result.json`, median
round; the script reproduces 10.376 from those parts). CPU prefill there is
36 to 40 ms per prompt token. The projected full NPU at G=1 is 26 to 31 ms
per prompt token, so most of the possible prefill gain comes from moving
prefill into PL at all, before any reuse.

## What it costs

| G | Lanes | Extra LUT | Extra DSP | Share of device LUTs | Activation, score and gate/up storage |
| ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 4 | 0 | 0 | 0 | 266 kbit, about 7 RAMB36 |
| 2 | 8 | 32,960 | 168 | 28% | 532 kbit, about 14 RAMB36 |
| 4 | 16 | 98,880 | 504 | 84% | 1,065 kbit, about 29 RAMB36 |

One lane (`gemma_head_lane`: unpacker, 64-block activation store, exact Q8
dot product) maps to 8,240 LUT, 2,155 FF, 42 DSP with Yosys for the KV260
family. The head alone maps to 47,192 LUT today. Storage is not the limit:
it fits block RAM at every G and needs no URAM. Each position also needs its
own accumulators; they are inside the lane count. Not counted: a wider body
writer, a second GEGLU staging path, and the control for per-position row
counters.

## Dependencies

Checked by reading the RTL at `692b0fa` and the M4 head.

- **Projection and FFN commands** use only the position's own vector. All G
  inputs exist at the start of a layer. Each row's dot product is the same
  operations on the same operands in the same order, so the scores are bit
  for bit the same. No value crosses between positions.
- **Causal attention** is the one coupling. In layer-major order the keys and
  values of all G positions are appended before attention runs. Position i
  must still see only keys up to i. The descriptor already carries the
  visible key count from the position, so that part holds.
- **Local (ring) layers break it for long contexts.** In the 15 layers with
  the 512-row ring, appending position j overwrites ring row j mod 512.
  Position i still needs row i − 511 once i is 512 or more, and position
  i + 1 in the same group overwrites exactly that row. The move endpoint's
  live-window check would reject it. So a group may not extend past position
  511 in the ring layers. It holds for 6 and 28 prompt tokens; a general
  design must fall back to G=1 there. The three global layers have no such
  limit.
- **Scheduler.** The deck and scheduler hold one position register and step
  commands token by token. Layer-major needs a new command order and a
  position field per command. That is a new deck and a scheduler change.
- **Decode** is unchanged: G=1 uses the first lane set only.

## Exactness contract

Nothing changes in the numeric contract. The observable implication is that
every intermediate for every prompt position must equal the token-major
value: residual stream, projections, cache rows and attention outputs. The
existing exact oracles already compare a batched reference (the CPU runs
prefill as one batch over all prompt positions) with per-position recipes,
and they matched on the board for both prompts (`../exact-board/board-review.md`).
That is evidence that per-position arithmetic and batched order agree; it is
not a test of a layer-major hardware schedule.

## First experiment that would falsify it

Cheapest first:

1. **Fit, offline.** Map the head with eight lanes and add it to the mapped
   size of the integrated design Codex is routing. If the sum is over the
   device or over what the current image leaves free, G=2 is dead and so is
   everything above it. I could not do this step: I have no routed
   utilization for the integrated image. This is the experiment I would run
   first, and it needs one number from the img02 or img03 report.
2. **Limiter, from existing data.** If on the board ops 16 and 17 are not
   stream-limited (for example the four-port read rate at 125 MHz sits below
   64 bytes per clock), a second lane set does not shorten the pass. The R19
   simulation says they are stream-limited; the board has not said so yet.
3. **Order, in simulation.** Replay two prompt positions through the existing
   RTL with commands reordered layer by layer and compare every committed
   byte with the token-major replay. This is the first test of the ring and
   visible-key reasoning above. It needs the full-system replay, which this
   study was asked not to run.

## Limits of this study

- Prompt lengths 6 and 28 are taken from the request, not re-counted.
- R19 cycles are simulated with two memory responders, not measured.
- The head time is a lower bound; no head command is in the R19 positions.
- The lane size is a Yosys mapping, not a routed result.
