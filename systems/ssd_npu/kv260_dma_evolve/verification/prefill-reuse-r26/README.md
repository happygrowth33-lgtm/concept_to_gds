# R26 prefill reuse and R28 selective clock scaling

The measured R26 experiments show that two prompt positions can share the same weight bytes and preserve native FP32 results. They exercise one projection in layer 0. For the complete two-prompt workload, at 24/12, even eliminating the entire redundant projection/FFN weight-transfer cost gives a **conditional 8.59% increase** in delivered rate at group size two. Covering only the op16 weight streams gives 2.38%. These percentages come from the independent workload model below. No resident image or board benchmark changed.

## Workload and correction

The archived board oracle and each of three KHH2 board rounds agree on all prompt IDs, output IDs and delivered bytes. The short and storage prompts have 6 and 28 input tokens and both produce 16 output tokens. These require 21 and 43 input positions, respectively. Each request runs its first head on the final input prompt position and a further 15 heads on feedback positions. The physical KHH2 hybrid measured **10.376 delivered and 16.418 post-first tokens/s** in the middle of three rounds ranked by delivered rate. Its host-inclusive interval includes tokenization, host work and the first generated token. [Board oracle](../../../gemma_board/evidence/ollama.json) · [KHH2 rounds and timing](../../roofline/four-port/result.json)

Claude’s original R26 script uses position 2 as a constant per-position body and 2,785,280 ideal read clocks per head. Position 2 has no head command. The raw traces do contain PC545/op14 in positions 5 and 6. Each costs 3,145,792 clocks at 1/1 or 3,145,849 at 24/12. Each gather also includes PC543 and PC544. Replaying the original source and inputs reproduces every published numeric field, including its predicted G2 gains of 10.56% and 9.23%. The original prose and script are preserved under their attribution. Its original result SHA-256 was `f7dfd81eee5c12d2aa55987891797a1912e5ee7993e9dea0bf224fbe29e46a5d`. The public JSON replaces two machine-local input paths. [Original study](study-original/README.md) · [Original numerical result](study-original/result-public.json)

Claude’s corrected v2 counts all 16 heads and incorporates the 14 completed short-request intervals available at its snapshot. Its corrected PL-only G1/G2-port rates are 12.533/13.753 at 1/1 and 11.185/12.147 at 24/12. Our independent rates differ by at most 0.005 tok/s. The small difference reflects the corrected study’s fitted command costs, partial observed spans and rounded aggregation versus our explicit MMIO intervals and post-position-6 attention growth. Its more aggressive all-stream-sharing case yields +11.26% or +10.00%, assuming every stream-command clock on skipped passes disappears. Both original and corrected scripts reproduce all published numerical fields from the evidence checkout. [Corrected producer study](study-corrected/README-v2.md) · [Frozen partial position trace](study-corrected/position-timing.csv)

The audit uses the archived R19 READ_LINES=1 traces and reconstructs the first seven MMIO intervals exactly, including poll rounding and gather reads. The seventh interval ends after the second generated token. For longer requests the model holds the position-6 body fixed and adds the measured 10,962 attention clocks per additional key position. It uses the measured gather tail for every output. For storage, positions 5 and 6 reuse the measured pre-gather body and its host protocol, moving the first gather to position 27. As an independent holdout check, the 24/12 short model fitted from positions 0–6 matches the observed intervals at each of positions 7–13 exactly. The 14-position snapshot is partial. The remaining positions of both requests still rely on extrapolation. Startup before the first token call, CPU tokenization, driver work and real DDR contention are outside this model. All candidate rates assume a 125 MHz system clock. Delivered rate is 32 divided by the sum of the two modeled request intervals. Post-first rate is 30 divided by the sum of the two feedback intervals. [Trace, per-position clocks and model outputs](audit.json) · [Raw R19 cases](../hp0-readline-r19/matrix)

## Conditional full-workload reuse

| Fixed responder | G1 delivered | G2 op16 only | G2 op17 only | G2 op16 and op17 | G2 both gain |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1/1 | 12.529 | 12.865 | 13.366 | 13.748 | 9.73% |
| 24/12 | 11.183 | 11.450 | 11.845 | 12.144 | 8.59% |

Units are projected delivered tokens/s. In a G2 prompt there are 3 or 14 removable complete weight passes. The 106,536,960-byte arena consists of 31,334,400 op16 weight bytes and 75,202,560 op17 weight bytes per position. The latter count comes from 12 measured 348,160-byte weight streams per FFN across 18 FFNs. For the chosen coverage, the model removes one weight pass per skipped position at 64 bytes per system clock, with no charge for extra lanes, buffering, fanout or control. It keeps the rest of each interval fixed. All savings apply before the first output. Fully hidden reuse would give 0% and added stalls could reduce throughput. Actual coverage of one projection is smaller than either full opcode class. The JSON also reports G4 and G8 sensitivities. [Arena geometry](../resident-readline-r25/binding/profile.json) · [Independent calculation](audit.py)

## Bounded RTL evidence

| Experiment | Weights, B1 → B2 | Clocks, B1 → B2 | Additional stalls, B1 → B2 | Numeric check |
| --- | ---: | ---: | ---: | --- |
| One lane, K640, rows 0–15, two positions | 1,360 → 680 accepted 16-byte beats | 3,012 → 2,052 | 3,877 → 2,666 | 32 FP32 words |
| Four readers, two heads (eight compute lanes), K640, 2,048 rows | 2,785,280 → 1,392,640 bytes | 53,275 → 28,654 | 53,649 → 29,023 | 4,096 FP32 words |
| Four readers, four tagged compute lanes, K640, 2,048 rows | 2,785,280 → 1,392,640 bytes | 53,275 → 31,735 | 53,649 → 32,103 | 4,096 FP32 words |

All three fixtures use layer-0 FFN gate input from native capture `395c176e…`. The single-lane serial vs paired fixture measures through the eighth output beat. Both consume 86 activation beats and emit eight output beats. It adds 107 mapped LUTs (8,062 → 8,169), with 1,896 FFs, 43 DSPs and 8 RAMB36 blocks in both maps. Useful activation capacity grows from 680 to 1,360 bytes. At this single-ingress/single-lane boundary, 2,044 and 1,084 clocks are ideal overlap floors. Those overlapped implementations were not measured. Both protocol controllers passed depth-5 k-induction with the arithmetic lane abstracted. Opposite-position and corrupted-result controls failed as expected. The package preserves the authors’ source bindings and the independent traffic check. [Spec and scope](slice/spec.md) · [Native fixture and checker](slice/evidence/simulation.json) · [Source revision](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/9fd93709beb20e0e3fc237fd02e8a68983aa5a74/designs/gemma_prefill_pair)

The deployed graph fuses FFN work in op17. This four-reader experiment submits an isolated gate projection through op16. The op16-only workload model covers actual op16 invocations such as Q/K/V/O and gives the isolated gate experiment no credit for accelerating deployed op17. The four-reader subsystem duplicates a complete production head, going from four to eight compute lanes, and multicasts the weight reads. Its 24/12 tests measure first issue through final retirement and check all 4,096 results under both readiness profiles. It consumes 1,376 activation bytes and emits 16,384 output bytes in all four runs. The head-preserving macro estimate is 38,898 → 78,318 LUTs and 173 → 346 DSPs. This estimate preserves independently mapped macros, so flat specialization and physical routing could change it. Claude's original four-lane replication estimate of +32,960 LUTs/+168 DSPs uses a separate single-lane map. These results provide workload, numeric and resource evidence for different implementations. [Subsystem source and measurement boundary](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/c981f965e3dd10fd44aca2595f95ce2adf1580f4/experiments/op16-pair) · [Four-port receipt](four-port-op16.json) · [Preserved-macro area](four-port-area.json)

The four-lane implementation interleaves two positions on the same physical dot pipelines, with four native readers and two serialized output writers. Each pipeline retires 512 row pairs. Every one of the 2,044 steady intervals per profile takes 54 clocks, including two with a ready dot pipeline waiting for a complete input block. The measured issue-to-retirement intervals demonstrate reuse on the full-size isolated op16 projection under both response profiles. A matched dot-pipeline-only map changes 6,286 → 7,044 LUTs and 1,484 → 1,754 FFs, with 42 DSPs in both. For four arithmetic lanes this implies +3,032 LUTs, +1,080 FFs and zero additional DSPs before integration. This map excludes readers, activation RAM, result storage/writers and shell. The full integrated graph and candidate routed timing remain unmeasured. [Tagged four-lane implementation](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/cd036aa36f9c72b5fc13fbd702cc7e0eecdffb8b/experiments/op16-contexts) · [Tagged four-lane receipt](four-lane-contexts.json) · [Dot-pipeline-only area](four-lane-dot-area.json)

## R28 frequency sensitivity

AGY’s user-provided R28 handback projects 14.32 and 15.91 combined tokens/s (+19.9% and +33.2%) at 166.7 and 200 MHz, and 21.62 and 24.28 post-first tokens/s. Its quoted “<500 LUTs” applies to the bridge alone. SmartConnect, reset and clock integration, timing closure and any required replication lie outside that estimate. The sensitivity below keeps the R19 poll, control, attention and all other ineligible cycles at 125 MHz. For each eligible command it takes the slower of ideal frequency scaling and the observed byte count divided by 11.996 GB/s. That bandwidth is an assumed service cap borrowed from measured KHH2 four-port active reads. It does not establish that a resident image can obtain the same service. Fixed absolute response delays, writes, clock-crossing stalls and available DDR bandwidth can further reduce gains.

| Responder | Stream MHz | Unchanged delivered | Head-only delivered | Op14/16/17 delivered | Op14/16/17 change | Op14/16/17 post-first |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1/1 | 166.7 | 12.529 | 13.602 | 15.171 | +21.09% | 23.250 |
| 1/1 | 200 | 12.529 | 14.210 | 16.956 | +35.33% | 26.336 |
| 24/12 | 166.7 | 11.183 | 12.030 | 13.251 | +18.49% | 20.921 |
| 24/12 | 200 | 11.183 | 12.503 | 14.598 | +30.54% | 23.395 |

These are modeled PL-only rates, with 16 heads per request. The physical KHH2 measurement includes board E2E work and uses a different datapath. The archived KHH2 img04 timing report shows +0.296 ns setup and +0.011 ns hold at its fabric clock. Its source is `48451ded003bbdc7add0c57da73cc4fc79a352b5`, image SHA-256 `baccdc8b192613ff22e19d579073371e015ceebf1e1f1e844b13ecd6c9990c9d`, and timing report SHA-256 `a6497ecf69000c564694d14665ab7edb34a40013cb90588cb45b50c58a163046`. R28 has no resident post-route or board result here. [Measured KHH2 service counters](../../roofline/four-port/device.json) · [Selective clock model](audit.py)

## Replay

From this directory in the evidence checkout, run these lightweight checks. The first command checks every published artifact. The remaining commands use Python's standard library and archived numerical traces.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B reproduce_original.py
python3 -B slice/model.py slice/evidence/simulation.json
python3 -B audit.py --check
```
