# Independent FFN integration evidence

The scalar comparison replays the previously captured Gemma 3 270M
layer-0 gate and up projections. The same 4,096 weight rows and one
captured decode activation feed each implementation. An integer oracle
unpacks the little-endian Q8_0 scales and signed lanes, floors each
exact scaled dot at Q40, and checks every row ID and output. Each case
uses the same archived testbench and fixed xorshift seed schedule.

| Candidate | Four engines, no source stalls | Four engines, seeded stalls | Exact real Q40 checks | Continuous descriptor boundary |
|---|---:|---:|---:|---|
| Baseline | 43,574 cycles | 58,433 cycles | 24,576 | Fails |
| Fix1, phase-steered buffers and staged activation store | 43,574 | 58,433 | 24,576 | Passes |
| Fix2, three-beat constant-slice gearbox | 43,574 | 58,433 | 24,576 | Fails |
| Fix2 guarded revision, same gearbox with terminal ready gating | 43,574 | 58,433 | 24,576 | Passes |
| Combined, Fix2 assembler inside Fix1 interface | 43,573 | 58,432 | 24,576 | Passes |

The 24,576 checked values per candidate are six replays of the same
4,096 rows at one, two and four engines under both offer regimes. All
timed implementations accept 2,788,032 stream bytes per x4 run.
The combined candidate's measured rates are 99.977% and 74.553% of the
simulated four 16-byte-per-cycle interfaces. The one-cycle change is
limited to the handoff between activation and weight input. Fix2 keeps
all per-row output timestamp bytes identical to baseline. Fix1 keeps
the group total but shifts some per-row timestamps under input gaps.
All five pass the finite empty, odd-row and zero-activation tests and
the separate nonfinite, scaled-term overflow, accumulation overflow,
and valid-control flag diagnostics.

The boundary experiment freezes the same 40 concatenated commands for
all candidates. A descriptor has a known beat count and the source
continues offering data for its successor. The first nonempty command
has 86 declared beats. Baseline and immutable Fix2 both accept 87 and
fail under all four combinations of seeded input gaps and inter-command
idle gap. Guarded Fix2, Fix1 and the combined design each pass every combination,
checking 160 row values and 8,531 exact accepted input beats per run.
The baseline-compatible finite replays supply exactly the declared
beat count, which explains their PASS despite this separate failure.

The combined source keeps the staged activation store, arithmetic and
top-level ports byte-for-byte from the frozen Claude Fix1. Its replacement
gearbox uses Fix2's one-hot constant taps and three captured beats, with
Fix1-style pulse and input-ready ownership through command boundaries.
The source manifest is `combo/rtl.sha256`.

## Weight-stationary prefill

The separate prefill fixture contains 28 real storage-prompt positions.
Every one of the 114,688 fixture Q40 values was independently regenerated
from exact integer Q8_0 inputs. The timed batch-eight comparison uses the
same first eight positions in each independent candidate run and in
eight separate scalar commands. Each option uses one 128-bit stream.
The table uses the official immutable snapshot in `fix3/rtl.sha256`.
The official kernel SHA-256 begins `2128305d`; it replays the same row
traces as the earlier provisional snapshot.

| Batch-eight comparison | No source stalls | Seeded source stalls | Weight beats | Activation beats |
|---|---:|---:|---:|---:|
| Eight repeated scalar commands, one compute lane | 1,393,072 cycles | 1,856,448 cycles | 1,392,640 | 344 |
| Stationary weights, one token lane | 655,766 | 655,893 | 174,080 | 344 |
| Stationary weights, four token lanes | 174,483 | 232,524 | 174,080 | 344 |
| Stationary weights, eight token lanes | 174,463 | 232,504 | 174,080 | 344 |

Each prefill run checks all 32,768 row/token outputs and exact payload
counters. The one-lane comparison keeps both compute and port budgets
fixed and gives 2.124× unstalled and 2.830× seeded cycle speedups. The
four-lane run trades compute area for 7.984× reduction in cycles. With
the same stream width, eight lanes save only 20 cycles on this matrix.
Stationary weights reduce total accepted bytes from 22,287,744 to
2,790,784, including the identical 344 activation beats. The scalar
command sum excludes additional host launch gaps. The seeded profiles
use the same deterministic offer generator, restarted on each separate
scalar command. These are isolated layer-zero RTL results. Board DDR,
runtime integration, GELU, product throughput and routed timing remain
outside this independent comparison.

Batch one on one token lane takes 174,155/232,077 cycles, 21 cycles
more than the scalar command. Batch four on four token lanes takes
174,287/232,272 cycles. A three-position tail on that four-lane build
passes all 12,288 row/token checks in each test and never emits an
inactive-lane token. It takes 174,243/232,204 cycles. The checked
evidence here is simulation of the stated inputs and stall schedules.

## Replay

Use `python3 replay.py candidate/rtl RUN_DIR` for the scalar replay.
Use `python3 check_flags.py candidate/rtl RUN_DIR` for the arithmetic
flags. The fixed four-way `python3 check_boundary.py` writes one set
of boundary runs. Each command requires a fresh output directory.
`prefill.py` checks the prefill oracle against the frozen byte fixture
and has separate `baseline` and `candidate` modes. The baseline takes
the single-engine `Vparallel_tb` built by `replay.py`. Candidate mode
takes the directory of prefill RTL source files.

The minimal release contains hashes, source and checked summaries. To
regenerate the initial decode hex and the signed odd-row hex, use the
archived `offline-matrix/projections/run.py` with its pinned layer-zero
decode capture, model IO parser, original RTL and authenticated GGUF.
The prefill input regeneration is `ffn-fixes/fixtures/build.py` with
the locally authenticated storage prompt capture and GGUF from its
manifest. Regenerate the continuous-offer synthetic test payload and
plan in a disposable copy of the Claude Fix1 `multi.py` workspace. The
manifest hashes gate all of these byte inputs before replay. The main
replay uses Verilator, and the directed tests use Icarus Verilog.
