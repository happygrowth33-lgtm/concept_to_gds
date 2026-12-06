# Deterministic matrix review benchmark

Each invocation tests one candidate, one policy, and one seed against the storage filter or GEMM contract. Icarus Verilog 12 and Python 3 were used locally. From the repository root, run the following commands.

```sh
python3 systems/verification/matrix_review_pilot/bench/smoke.py
python3 systems/verification/matrix_review_pilot/bench/runner.py --design storage_filter \
  --rtl designs/storage_filter/rtl/storage_filter.v --policy schedule.json --seed 17
```

A policy is a JSON array of eight four-integer arrays, or an object with that array under `schedule`. The CLI accepts a file or inline JSON. The factors in each slot are source, sink, data and reset.

| Factor | 0 | 1 | 2 |
| --- | --- | --- | --- |
| Source | Continuous | Seeded offer probability 0.58 | Seven offer cycles in a period of thirteen, seeded phase |
| Sink | Always ready | Seeded ready probability 0.62 | Eleven stalled cycles in a period of seventeen, seeded phase |
| Storage data | Signed lanes in −12…12, independently random threshold 16…120, sequential ID | Signed extrema, equality thresholds, directed maximum distance and zero distance | Full signed range, random 16-bit ID, threshold cycles through score −1, score, score +1, clipped to field |
| GEMM data | Signed lanes in −12…12, K=4 | Extremal and small signed lanes, K=1 | Full signed range, K cycles through 1,3,2,7,5,4,9 |
| Reset | Start of slot | Also at local edge 31 | Also at first opportunity from edge 16 after stalled output or partial tile, or from edge 34 after accepted input, with fallback at edge 47 |

Each slot begins with synchronous reset and fresh source, sink, and record-generator state. Distinct seed, slot, factor role, and reset epoch identify the private random streams. The records for both epochs are precomputed. An input offer retains valid and its payload until accepted or reset. Mid-slot reset clears the software reference queue, aborts any input tile and starts a fresh input record stream.

Each slot contains 64 stimulus edges including resets, then 16 ready-high drain edges. Drain starts no new inputs and completes an outstanding source offer if one exists. The full invocation contains **512 stimulus edges and 128 drain edges**. Every candidate runs every edge even when a check fails. A partial GEMM tile without an accepted last beat owes no output and is aborted by the next slot's reset. The 16-edge allowance sets bounded completion for accepted matching records or completed tiles. The original storage workloads' p99 limits and physical timing are outside this synthetic suite.

The simulator samples settled interface values immediately before each rising edge. Python independently calculates every accepted storage record's signed L1 score and inclusive comparison. For GEMM it collects the accepted input beats and computes row-by-column dot products modulo 2³² for each of the four rows. A FIFO of expected payloads is compared whenever the DUT asserts output valid. Each transfer removes one entry. The checker verifies reset masking, queue order, payload stability through stalls, absence of unexpected outputs and interface control validity. GEMM adds row framing, exclusion of new inputs during drain, and the one-beat-per-cycle contract in fully continuous, ready-high slots. Storage may pipeline freely within the stated drain bound. A slot with offered input must accept at least one beat. Scoreboard failure names and counts continue to accumulate after the first divergence, so later errors can be consequences of the first.

The JSON result gives a status of `pass` or `fail` and shell exit code zero for completed runs. Compilation, simulation, malformed schedules and incomplete traces report `error` and return a nonzero exit code. Per-slot `first_failure.cycle` is zero-based, local, and includes reset and drain edges. For a detected candidate the first chronological edge (one-based) equals `80 * slot + cycle + 1`. The `cycles` field counts observed interface edges and `assertions` counts dynamically applicable predicates. `max_response_cycles` is the greatest output-transfer edge minus the corresponding input-transfer edge for a returned storage hit, or the final input beat of the matching GEMM tile. Backpressure is included. The input and output counts span all reset epochs.

`stimulus_sha256` covers the generated memory contents including unused records. The paired `trace_sha256` also covers DUT responses, input offers and actual reset placement. Replay the same command with the same Python and simulator versions to reproduce both hashes. Active-reset opportunity, offered-record sequence at each cycle, and transfer counts may differ by DUT response. Wall time includes input generation, process execution, scoreboarding and compilation on a cache miss.

The smoke command exercises the repository's two original RTL tops and the interchangeable pipelined storage implementation at seeds 17, 29 and 43. It also checks deterministic replay and infrastructure-error isolation. Results for the nine clean runs are in `smoke-results.json`.
