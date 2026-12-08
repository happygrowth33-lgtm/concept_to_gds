# Overlapping two adjacent Q8 rows with one arithmetic pipeline

On a 4,096-row N4 head slice with an aggregate 12 GB/s DDR model, overlapping adjacent rows shortened two selective head commands by **10.43% and 12.47%**. With 6 GB/s the savings fell to **2.42% and 2.68%**. The resident scheduler independently shortened three real-decoder op14/16/17 commands by **5.53%, 5.02% and 3.66%**. These are bounded RTL timings. Full-vocabulary, full-token, physical timing and board performance remain unmeasured.

## Hardware change

The original dot fences the first block of the next row until the previous score retires. A Q8 block takes four pipeline stages to reach the accumulator. With a last block accepted on edge 0, it accumulates on edge 4. Edges 5, 6 and 7 use the same four FP adders for pairs, halves and the final row score. The new controller can accept the next row's first nonterminal block on edge 4. That block first needs the accumulators on edge 8. The pair-reduction edge clears the old accumulators while capturing the old pair sums. Native FP32 parity, four-lane ordering and all numerical operator instances are preserved.

One credit reserves the result register from acceptance of a row end through output handshake. An indefinitely stalled consumer can backpressure the following row's terminal block. The sink can stall for any length while retaining its score. Two consecutive single-block rows also honor that credit. Three empty issue slots per ordinary row remain necessary for this design's shared adders. An unconstrained 20-block row can therefore reach a 23-clock interval.

R25 interleaved two **positions** with separate context state. D4e retimed producer and arithmetic paths while retaining a row fence. This candidate uses one activation context and one set of eight FP32 accumulators. It adds no FIFO, second dot, external tensor or command. A FIFO alone ahead of the original dot can accept additional bus beats temporarily, but still waits on the old dot's row fence.

The actual resident dense lane and the N4 stream allow subsequent row blocks before retirement. Two legacy clients rely on a retirement boundary, including the older exact-FFN transition from UP to FLUSH. They explicitly select serialized mode. Its input/output handshake, block valid/parity and reduction timing match the frozen control under induction. New client integrations must establish when the next row's activation and phase become valid.

## Accepted 128-bit traffic and scores

Each entry below gives **original → overlap clocks per completed row** over 240 warm row intervals, after score 16 of 256. The same A/B fixture supplied the activation and weights. A held input beat remains valid until accepted. The paced source grants 15 slots per 16 or 32 clocks and holds pending beats. These patterns represent equal-port offers at 200 MHz. The complete N4 and scheduled-command tests below enforce a single shared budget across ports.

| Actual row | One beat/clock | 15/16 slots | 15/32 slots | Per-port wire minimum at one beat/clock |
|---|---:|---:|---:|---:|
| LM, attention query, FFN gate/up, K640 × 34 B/block | 48 → 43 | 50.458 → 45.717 | 91.075 → 90.667 | 42.5 |
| N4 upper head, K640 × 18 B/block | 28 → 23 | 29.333 → 24 | 48 → 48 | 22.5 |
| Attention output, K1024 × 34 B/block | 73 → 68 | 77.333 → 72.533 | 145.067 → 145.067 | 68 |
| FFN down, K2048 × 34 B/block | 141 → 136 | 149.713 → 145.067 | 290.133 → 290.133 | 136 |

K counts elements; each block covers 32 elements. For example, K640 occupies 680 bytes/row dense or 360 bytes/row upper. At four lanes and 200 MHz the raw wire ceiling is 12.8 GB/s. Uniform service from a 12 GB/s shared budget puts the K640 wire floors at 45.333 and 24 clocks per lane-row, respectively. A 4-byte N4 score spill raises the upper floor to 24.267 clocks; at 6 GB/s it becomes 48.533. In the coupled N4 test the average upper-stage cycles over 1,024 rows/lane went from 29.36 to 25.10 at 12 GB/s and 50.41 to 48.93 at 6 GB/s, including phase overhead. 12 GB/s is a campaign sensitivity bin informed by earlier KHH2 traffic counters. The service rate of a routed img03 or N4 image remains unmeasured.

The native-order Python oracle calculates exact and upper LM scores independently from signed input bytes and binary32 rounding. The body fixtures use separately captured native expected outputs. Tests check every result word, row ID, count and accepted block. A separate raw-dot test varies signs, row lengths 1–64, input bubbles and long output stalls. One run resets the unit while a score is stalled, then restarts all rows. The upper-lane fault run injects an invalid scale into the first row and a transport error on the final beat, checking the two fault signals and every later score. [Stream counters](results/stream.csv) and [raw-dot completions](results/direct.csv).

## Actual command controllers

The N4 run uses the complete 4-port N4H1 controller, U spill, sparse gather, fallback and write completion with 4,096 rows and a proportional cap of 256. The existing C++ reference checks all spilled U words and final scores/winners. Original and candidate use identical pinned private head inputs, 200 MHz and a common read/write budget. Requests have a 192 ns read floor and a 96 ns B floor, rounded up to head-clock edges (195 and 100 ns). These slices contain real weights for the first 4,096 vocabulary rows and real captured activations. Survivor fractions and winners describe this window.

| Position and route | Survivors | Winner | GB/s | Original clocks | Overlap clocks | Time saved |
|---|---:|---:|---:|---:|---:|---:|
| 1, selective | 158 | 532 | 12 | 41,728 | 37,376 | 10.43% |
| 1, selective | 158 | 532 | 6 | 63,462 | 61,926 | 2.42% |
| 3, selective | 59 | 563 | 12 | 34,912 | 30,559 | 12.47% |
| 3, selective | 59 | 563 | 6 | 56,586 | 55,067 | 2.68% |
| 0, cap fallback | 261 | 506 | 12 | 115,764 | 107,128 | 7.46% |
| 0, cap fallback | 261 | 506 | 6 | 164,493 | 163,078 | 0.86% |
| 0, cap fallback and periodic stalls | 261 | 506 | 6 | 166,902 | 166,902 | 0% |
| 0, plain exact | — | 506 | 12 | 50,346 | 48,352 | 3.96% |

All paired scores, winners, fallback decisions and W bytes agreed. Selective and plain R bytes matched. During the unstalled 6 GB/s position-0 fallback, each of HP0 and HP1 accepted 688 fewer R bytes before the globally broadcast cap stop. The other ports matched. The check pins these two deltas and requires equality everywhere else. At 6 GB/s with periodic stalls the entire fallback command showed zero improvement. [Per-port traffic and phase clocks](results/n4.json).

A separate coupled resident-scheduler replay used 125 MHz system / 200 MHz head, 731 ps phase offset, the same absolute first-R/B model and a single 12 GB/s R+W budget. Native op16/17 and a 4,096-row real-weight one-hot op14 window ran consecutively. Results share native token 3549 and identical ordered AR/AW/accepted W payload, strobe and last witness hash `1c901c72902b65377693c0f0bc9e26f507943f24e1e0dfae7c811ac8e0752fc2`. The original comes from the pinned original-200 qualification. The candidate reran the final parameterized RTL in the same harness.

| Scheduled command | Original µs | Overlap µs | Accepted R beats | Accepted W bytes |
|---|---:|---:|---:|---:|
| op14 exact LM | 246.616 | 232.976 | 174,123 | 4 |
| op16 projection | 67.712 | 64.312 | 43,563 | 4,096 |
| op17 fused FFN | 372.328 | 358.696 | 261,163 | 2,560 |

[Configuration, stage digests and paired scheduler witness](results/scheduler.json).

## Verification and implementation scope

| Requirement | Evidence |
|---|---|
| ROW-1 | Per-row score and ID, command-level native outputs, raw backpressure/reset, prior-serialized control miter |
| ROW-2 | Yosys control induction on original RTL after cutting arithmetic cones. It proves arbitration excludes accumulation during reduction, parity resets at row boundaries, credit conservation, exact publication timing and no score write while stalled. Earlier-issue-by-one and missing terminal reservation mutations both fail. Floating-point values are independently checked on fixtures. |
| ROW-3 | Seven native/high streams × three service profiles per arm; full coupled scheduled op14/16/17; sixteen N4 cases (eight A/B pairs) |
| ROW-4 | Matched isolated Yosys 0.64 XCUP dot maps. LUT1–6 6,286 → 6,404 (+118, 1.88%); FF 1,484 → 1,483; DSP48E2 42 → 42; CARRY4 400 → 400. Mapped fanout, place/route slack, area of the whole accelerator and power require a separate physical run. [Cell counts](results/area.json). |

The N4 simulation and isolated area mapping used the exact default specialization before the legacy opt-out parameter was added. The proof runner strips the constant selection from the published source and requires byte-for-byte SHA-256 `19fa121412ffd26bd927ebd449f6a8b9d3adc765421f19e4a0484c9ff3746a69`. The lane suite and final real scheduler compiled the parameterized source, SHA-256 `c50fd5cd57f4e7f8537d91c110fed4cf874e6c47f967aedd9f9f3a3afca91c86`. Simulator Verilator 5.046. Source commit `fa62470664b2f6a7c55af27452697f99b2e17f26`; frozen original `692b0fa99a6774530a119c5d3be207e87f4090b2`.

## Replay

Run each launcher serially with fresh output directories, Python 3.11+, Verilator and Yosys. Set `BUILD` to an absolute, existing, experiment-only directory. The control proof and isolated map need only this checkout and its baseline Git history. For the native lanes, fetch the first-pass lane at `cea11ddf553aebe931968ab2af01b6250739774d` into the local object database. Supply authorized private model and captured body fixtures to replay the quantitative runs. The lane launcher verifies all three input-arena hashes and the captured body files. Use those same head and hidden inputs for N4. The N4 launcher additionally needs a clean standalone N4H1 source-only checkout at `09f14cbc10b8d11f0e07d93dc440d6ab402588ab`. The scheduler uses the original-200 stage and verification checkout at `e91cc8db5e3f880bbf3c7858d60a37bf649aef8c`. Source pins and manifests protect against silently substituting a different workload.

```sh
P=designs/gemma_q8_exact/interrow
python3 "$P/control.py" "$BUILD/proof-complete"
python3 "$P/bench.py" "$BUILD/lane-final" "$HEAD_WEIGHTS" "$HIDDEN_SHORT" "$PROJECTION_WEIGHTS" "$BODY_FIXTURES"
python3 "$P/n4.py" "$BUILD/n4" "$N4_SOURCE" "$HEAD_WEIGHTS" "$HIDDEN_SHORT"
python3 "$P/scheduler.py" "$BUILD/scheduler-final" "$ORIGINAL_200_STAGE" "$TIER_CHECKOUT" "$PROJECTION_WEIGHTS" "$BODY_FIXTURES" "$HEAD_WEIGHTS"
python3 "$P/area.py" "$BUILD/area"
python3 "$P/collect.py" "$BUILD" "$BUILD/results"
```
