# Fix 2 — packed FFN input gearbox

The candidate accepts the same Q8_0 stream and completes every tested row on the same clock as the baseline. It removes the 512-bit reservoir, variable insertion shift and occupancy counter from each engine. Four-engine pre-placement XCUP mapping used **1,893 fewer LUT1–LUT6 cells (16.46%) and 440 fewer FFs (4.56%)**. The measured throughput improvement in cycles is **0%**. The benefit sought is improved timing closure at a higher implemented frequency. A board rate requires separate evidence.

## Implementation

Eight GGUF blocks of 34 bytes occupy exactly 17 beats of 16 bytes. The receiver keeps the three most recent accepted beats. Its one-hot accepted-beat phase marks zero-based beats 2, 4, 6, 8, 10, 12, 14 and 16 as block completions. A block starts 0, 2, 4, 6, 8, 10, 12 or 14 bytes into the oldest of those three beats. Eight constant slices feed a one-hot multiplexer. Stalls freeze both history and phase; a completed block emits once on the following clock. Phase restarts after the 688-byte padded activation and continues across each 680-byte weight row. Odd-row padding belongs only at command end. A new command or reset discards incomplete history through phase and validity control.

The implemented tile `rtl/projections.v` has SHA-256 `9b8e547bba0b1ee036c0e00ef80b24fa5eb74276be5082dea8e2814727c578d7`. The dot-product RTL, Q40 scale arithmetic, result interface and parallel wrapper are preserved. The input contract supplies exactly the commanded beats. Each result sink is always ready.

## Identical baseline and candidate workload

The original Verilator testbench drove independent 128-bit ports with either ideal valid or fixed per-lane xorshift gaps. One captured Gemma decode activation per operator group feeds actual layer-0 GGUF weights. Inputs and results cover full gate/up and Q/K/V vectors. The integer oracle decodes both finite binary16 scales into exact multiples of 2^-24, computes signed dot products, floors each block to Q40 using arbitrary-precision integer division, then sums the row. The executable compares the complete ordered (global index, value, commit cycle) triples between the baseline and candidate, in addition to matching each value to the oracle.

| Gate/up engines | Ideal cycles, both | Seeded stalls, both | Bytes in, both | First / last commit, ideal |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 174,134 | 232,056 | 2,785,968 | 96 / 174,133 |
| 2 | 87,094 | 115,999 | 2,786,656 | 96 / 87,093 |
| 4 | 43,574 | 58,433 | 2,788,032 | 96 / 43,573 |

Each gate/up command returns 32,768 dense bytes. The two- and four-engine cases charge each port its own padded activation. All 12 comparisons passed, including QKV with four engines at 16,374 ideal clocks and 21,955 seeded clocks. Each implementation produced 33,792 checked values across those twelve jobs. SHA-256 covers every ordered row triplet. Separate inputs exercise zero/odd row counts, nonzero padding, seed-based starvation, signed/subnormal scales, index wrap, overflow/nonfinite flags, repeated commands and eight reset points. All 38 completed commands matched the scoreboard, including every legal-cycle ready/valid, busy/done, flags and row/beat transition.

The 26-clock bounded formal proof compared all 272 payload bits with the original gearbox using unconstrained 128-bit input words across a full 17-beat sector and three source gaps. An explicit assertion required at least eight block commits. Counter, reset, launch and done properties separately passed temporal induction. Longer commands, arbitrary stall schedules and full arithmetic are covered by experiments rather than that bounded sector proof.

## Logic mapping

| Four engines | LUT1–LUT6 | FF | DSP48E2 | RAMB18 / RAMB36 |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 11,499 | 9,641 | 140 | 0 / 0 |
| Fixed gearbox | 9,606 | 9,201 | 140 | 0 / 0 |

Yosys 0.64 at `d8dab5b32666564eca8e18f412973853ce006e61` used a single Verilog read in wrapper, projection, dot order, LANES=4, `synth_xilinx -family xcup -flatten -top projections_parallel -noiopad -noclkbuf` and the default ABC invocation. No seed override was applied. The matched repeat reproduced both complete stat JSON files byte-for-byte. An earlier diagnostic read the files with three separate commands and reversed module order; it counted 11,644 and 9,482 LUTs respectively. The selected command reproduces the prior campaign's baseline 11,499 exactly. LUT totals include only LUT1–LUT6 primitive instances.

## Reproduction

Provide the original published projections bundle and the licensed GGUF (SHA-256 `e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881`). NumPy, Verilator, Icarus, Yosys and a C++ compiler are required. These commands write generated raw model rows and simulator files under verify/. The published evidence includes the authoritative source hashes, oracle comparison records, scoreboard, mapping statistics and verification logs.

```sh
python3 compare.py --original /absolute/path/to/projections --model /absolute/path/to/model.gguf
python3 edges.py --original /absolute/path/to/projections
python3 formal.py --original /absolute/path/to/projections
python3 map.py --original /absolute/path/to/projections/rtl
python3 audit.py
shasum -a 256 -c rtl.sha256
```

The associated physical owner received exactly the three hashed RTL files before mapping. Kernel timing and the composite CPU–PL boundary require independent checks against their frozen top and constraints.
