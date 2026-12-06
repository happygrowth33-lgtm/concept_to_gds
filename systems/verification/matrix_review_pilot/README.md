# Does feedback improve RTL verification coverage?

**The first panel favored both agent proposals by one fault. The fresh panel favored the fixed baseline by one.** On the new panel the feedback-derived child detected exactly the same faults as its parent at every seed and its restricted mean time to detection increased by 1.64 edges. It did not qualify for independent follow-up under the preregistered rule.

Two original repository IPs, an eight-lane signed distance filter and a streaming 4×4 GEMM tile, ran on Icarus 12. A policy sets source traffic, sink backpressure, data and reset for each of eight slots. Each case, method and seed receives 512 stimulus edges and 128 drain edges. Every run uses all 640 edges, including after the first mismatch. The simulator, checker and data generator are shared. The panel author worked independently. Each seeded fault failed a separate directed witness, and six controls per panel passed every applicable witness. The two pristine controls repeat across panels.

## Matched matrix

Each sequence gives the fault count at the three listed seeds. The union counts each RTL fault once. “First edge” is the restricted mean across faulty case/seed pairs, assigning misses 640. Parentheses show the number of censored observations. Clean failures are counts out of six controls at each seed.

| Panel and seeds | Policy | Storage per seed | GEMM per seed | All per seed | Union | Clean failures | First edge (censored) |
|---|---|---|---|---|---:|---|---:|
| 1 · 17, 29, 43 | H0 fixed | 7, 7, 7 | 7, 7, 7 | 14, 14, 14 | 14/16 | 0, 0, 0 | 165.31 (6) |
| 1 | HC Claude | 8, 8, 8 | 7, 7, 7 | 15, 15, 15 | 15/16 | 0, 0, 0 | 116.65 (3) |
| 1 | HA Antigravity | 8, 8, 8 | 7, 7, 7 | 15, 15, 15 | 15/16 | 0, 0, 0 | 165.35 (3) |
| 2 · 53, 71, 89 | H0 fixed | 5, 5, 5 | 4, 4, 5 | 9, 9, 10 | 10/12 | 0, 0, 0 | 195.81 (8) |
| 2 | H1 selected HC | 5, 5, 5 | 4, 4, 4 | 9, 9, 9 | 9/12 | 0, 0, 0 | 201.75 (9) |
| 2 | H2 child of HC | 5, 5, 5 | 4, 4, 4 | 9, 9, 9 | 9/12 | 0, 0, 0 | 203.39 (9) |

On panel 1 both proposals found the same additional storage fault. The faulty filter clears a held result on reset only if the sink is ready. Both policies missed the same GEMM fault as the baseline. Its 24-bit accumulator truncates a legal long tile. The separate witness uses 521 beats, while the policy interface generates tiles of at most nine. The research-parent ordering selected HC on its earlier restricted mean after ties on coverage and seed means. Both original proposals qualified for fresh-panel follow-up. [Phase-one protocol](protocol.md) · [scores](primary/score.json) · [panel labels and witnesses](panel/manifest.json)

The child changed the third slot from mixed data to typical data while preserving intermittent source and sink and initial-only reset. Its provider saw the parent and aggregate first-panel feedback. The fresh panel had already been sealed. H0 alone detected a fresh GEMM mutant that retained a previous result when all four A lanes were zero. Its directed witness computes 3 × 4, drains four rows, and then checks the zero result of 0 × 7. H0 encountered a nonzero output where it expected a zero row at edge 445 on seed 89. Both H1 and H2 missed this fault on all three seeds. No second-panel policy passed the follow-up gate against its comparator. [Parent selection and gate](phase2/protocol.md) · [aggregate feedback](phase2/feedback.json) · [scores](phase2/primary/score.json) · [directed witness](phase2/panel/witnesses/gemm_tile/zero_tile.sv)

| Comparison | Unique faults won / lost / tied | Case–seed first detection earlier / later / tied |
|---|---:|---:|
| Panel 1 · HC vs H0 | 1 / 0 / 15 | 30 / 14 / 4 |
| Panel 1 · HA vs H0 | 1 / 0 / 15 | 28 / 16 / 4 |
| Panel 2 · H1 vs H0 | 0 / 1 / 11 | 14 / 11 / 11 |
| Panel 2 · H2 vs H0 | 0 / 1 / 11 | 14 / 11 / 11 |
| Panel 2 · H2 vs H1 | 0 / 0 / 12 | 0 / 3 / 33 |

This is one feedback-driven update of a verification schedule. Choosing the better of two proposals on the first panel introduces selection bias. Both panels use manually seeded functional faults on the same two IPs, related clean controls and the same limited traffic generator. The seeds repeat each case. These observations give no population-level estimate of model performance, zero false-alarm rate, production defect detection or sustained recursive improvement. No board, PS, physical implementation, or application performance was measured.

## Runs and provider usage

| Panel | Policy | Full runs | Compared edges | Predicate checks | Runner s | Host s |
|---|---|---:|---:|---:|---:|---:|
| 1 | H0 | 66 | 42,240 | 133,274 | 2.238 | 5.601 |
| 1 | HC | 66 | 42,240 | 140,670 | 2.108 | 5.465 |
| 1 | HA | 66 | 42,240 | 138,970 | 2.099 | 5.455 |
| 2 | H0 | 54 | 34,560 | 109,954 | 1.879 | 4.891 |
| 2 | H1 | 54 | 34,560 | 117,048 | 1.941 | 4.730 |
| 2 | H2 | 54 | 34,560 | 116,389 | 1.824 | 4.637 |

The primary matrices ran serially for 16.565 s and 14.299 s on arm64 macOS 15.5, Python 3.14.6 and Icarus 12.0. Runner time includes stimulus generation, warm-cached compilation or compilation on a cache miss, simulation and checking. Host time additionally includes launching the Python runner. Each whole-matrix time includes the serial loop and output writes and excludes authoring, witness generation, scoring, replay and publication. All 360 primary cells returned valid verdicts. The number of applicable checks depends on activity and failures. Equal edge exposure does not guarantee the same transaction count.

| Proposal | Direct provider wall s | Provider usage | Reported USD |
|---|---:|---|---:|
| HC · Claude Fable 5.2 | 4.469 | 2 input, 3,879 cache-write, 649 cache-read, 76 output | 0.0652498 |
| HA · Antigravity Gemini 4 Carbon Low | 491.873 total, 8.616 successful | Successful attempt 11,302 input, 69 output. Interrupted default attempt consumed unknown tokens. | unavailable |
| H2 · Claude Fable 5.2 | 16.731 | 2 input, 6,423 cache-write, 649 cache-read, 1,413 output including 1,337 thinking | 0.1594338 |

Reported dollar amounts use the Claude CLI's list-price estimates. Receipts and exact prompts cover these direct proposal calls only. H0 had no proposal call. H1 reused HC. Verification infrastructure development, orchestration, and other overhead are outside these usage figures. [HC receipt](policies/HC.json) · [HA receipt and interrupted attempt](policies/HA.json) · [H2 receipt and parent lineage](phase2/policies/H2.json)

## Reproduce

From a fresh checkout of the evidence branch, with Git, Python, Icarus Verilog, vvp and shasum on PATH, run the command below. The output directory must be new. The script rebuilds both panels and all 112 directed witness runs from the checkout's original RTL, verifies the hashes, reruns all 360 matrix cells, and compares every deterministic runner field and the case-level CSV to the evidence. Compilation runs locally and requires no provider credentials. [Stimulus and checker contract](bench/README.md) · [first-panel freeze](inputs.sha256) · [fresh-panel freeze](phase2/inputs.sha256)

```sh
./systems/verification/matrix_review_pilot/reproduce.sh /tmp/matrix-review-replay
```

Raw per-slot observations, failure predicates, elapsed times, and trace hashes are included for every scheduled run. [Panel 1 raw measurements](primary/cells.jsonl) · [panel 2 raw measurements](phase2/primary/cells.jsonl) · [panel 1 replay](replay/verification.json) · [panel 2 replay](phase2/replay/verification.json)
