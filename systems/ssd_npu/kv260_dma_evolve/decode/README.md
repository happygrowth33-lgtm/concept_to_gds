# Exact coarse screening for the Gemma decode head

A five-bit first scan and two exact seed rows recovered the archived global top two IDs **and exact Q40 scores on all 32 captured tokens**, over all 262,144 rows. With groups of 32 rows, the second scan visited an average of 2,449 full rows per token. The modeled traffic was 119.109 MB versus 178.259 MB for KHH1. The slowest-port ideal transfer time averaged 3,770,526 fabric cycles versus the KHH1 continuous-transfer floor of 5,570,603. Actual candidate board cycles remain unmeasured.

The two-port baseline achieves 5.639 million measured cycles per decode token. For the three-worker KHH1 replay, replacing the *measured* 32 timed head intervals with the candidate transfer floors at the same 213⅓ MHz would save roughly 280 ms across both requests. Under unchanged host timings this gives an optimistic 8.82–8.90% throughput increase. It leaves 179–181 ms per request pair for new stalls, setup and clock loss before missing a 3% improvement. On the slower four-worker replay the corresponding allowance is only 2.8–13.2 ms. Neither figure is measured speedup.

## What worked in the offline sweep

| First scan | Group rows | Exact seed rows | Mean ideal cycles | Worst ideal cycles | Group maxima SRAM |
|---|---:|---:|---:|---:|---:|
| 3 bits | 32 | 0 | 7,929,899 | 7,929,899 | 64 KiB |
| 4 bits | 8 | 0 | 8,158,708 | 8,578,119 | 256 KiB |
| 4 bits | 8 | 2 | 3,657,559 | 5,001,745 | 256 KiB |
| 5 bits | 8 | 2 | 3,697,893 | 3,759,565 | 256 KiB |
| **5 bits** | **32** | **2** | **3,770,526** | **3,982,945** | **64 KiB** |
| 6 bits | 32 | 2 | 4,338,166 | 4,369,705 | 64 KiB |

Three-bit bounds and four-bit bounds without exact seeds increased traffic. Five bits with 32-row groups was selected to trade roughly 73,000 average cycles against a 192 KiB reduction in local bound storage relative to five bits with eight-row groups. Four-port KHH2 already routed at 200 MHz in the archived campaign and passed sampled RTL tests. The prior campaign stopped before loading that image, leaving bandwidth and application benefit unresolved. The two-port screen changes bytes read per token and can be tested independently of port count.

## Arithmetic and fallback contract

For preserved width B, let D = 2^(8−B) and b = D floor(w/D). Every signed weight is exactly b+r for 0 ≤ r < D, including negative weights. Multiplying by a signed input a gives a term in [ab+(D−1)min(a,0), ab+(D−1)max(a,0)]. Summing 32 such intervals gives valid raw-dot bounds. Multiply both endpoints by the **signed** product of the two original scales and 2^40, swap endpoint order when negative, and floor both mathematical endpoints. Exact KHH1 uses the per-block floor. Summing those 20 intervals therefore encloses the exact row score. The prototype's binary64 evaluation is exact before flooring because two binary16 significands and a bounded integer dot fit 53 significant bits. Independent exhaustive checks covered all 327,680 width–weight–activation combinations for widths 3–7.

The second highest lower bound belongs to two distinct rows at or above that value. Exact evaluation of the two highest *coarse midpoint* IDs provides another valid second-place lower bound without reading the oracle. Retain the stronger threshold. A group can be omitted only when its maximum upper bound is **strictly below** the threshold. Thus every possible top-two row remains, including tied lower IDs. Exact rescoring orders by descending Q40 and ascending global ID. This proof applies to new activations and models meeting the numeric guards, independent of the 32 examples.

Before screening, check the model and cache epoch, all weight scales and input scales for nonfinite values, and bound every original accumulation prefix. Given global per-block maximum absolute weight scale M, bound each block magnitude by ceil(2^40 × M × |activation_scale| × 128 × sum |a|). Sum these bounds in a wide accumulator. The implementation requires the total below 2^62, protecting each int64 term, prefix and midpoint ordering. This prevents skipped rows from hiding an overflow flag. All exact candidate certification uses the original compiled q40_head_winner with recomputed global maxima and the original full row count. It requires a strict top-two gap greater than twice its independently recomputed radius. Selection of the same Q40 winner alone does not prove native greedy equivalence. Nonfinite input, unsafe envelope, invalid scan/epoch/flags, inadequate gap, ties or a transport fault require the existing full-head/native recovery protocol. In the offline evaluator, unsafe input or an uncertified capture fails the evidence gate. It never counts an emulated fallback as successful hardware coverage.

## Hardware handoff

The five-bit packed-dot front end reuses the existing signed 32-lane dot pipeline. RTL produced 5,145 correct lower/upper endpoint pairs in 5,148 cycles without stalls, then in 7,131 cycles with 1,379 held outputs. These include 5,120 blocks from real model data and 25 directed extremes. Yosys mapped one endpoint front end to 32 DSP48E2s, 759 FFs and 584 LUT cells plus carry/mux resources. Complete dual-port candidate utilization/Fmax are open. This RTL accepts one compressed block per cycle. It does not implement full-vector AXI issue, signed half alignment, both row accumulators, top-two seed selection, group storage or the second scan.

A board candidate needs a new versioned command. Keep original Q8 rows resident and bind them to a hash-checked, precomputed high-bit view (117,440,512 additional bytes at five bits with 448-byte row stride). Give each HP port a contiguous half. Scan coarse rows once, retain per-group max bounds and the top two lower bounds/midpoints. Read the two exact seed rows, then issue bursts only for selected groups through the existing exact head engine. Preserve both bounds and original data through completion. Report full coarse coverage, disjoint group/row coverage including skipped groups, per-port phase bytes, exact seed tags, no hidden errors, flags, certified top-two, and per-phase wall cycles. The historical all-row Q40 checksum cannot be reported by a skipping design. Keep KHH1 available when the proof or coverage fails. Adding a descriptor path for selected groups may cost DMA setup, DDR row changes and DDR space. The reduced ABI does not supply historical full-port top-four or all-row checksum telemetry. Qualify its new contract explicitly.

The cycle model charges aligned coarse rows, both activation prefixes, 43 beats per exact seed row and every 680-byte row in a retained group, including exact rows already fetched as seeds. It charges the slower port separately for each sequential phase. It assumes continuous issue and leaves the costs of group-table scanning, row routing, 4 KiB boundary handling, stalls, extra controller/BRAM state, software packing and changing clocks to RTL and board measurement. For the next stage run dual-port whole-command simulation against all captures with injected backpressure and failures; then compare full-vocabulary KHH1/candidate iterations on identical physical software, clocks, generated IDs and delivery bytes. Keep the fixed measurement and independent unseen holdout untouched.

## Reproduce and run new generations

Use the executable evaluator from this directory. It accepts bits 3–7, power-of-two groups 8–256 and zero or two exact seeds. Each call performs a new full GGUF computation and emits integer per-position top-two IDs/scores for the candidate and reference, coverage, certificate radius, matched result, aligned bytes and modeled port cycles. Requires Python 3.11+, Clang C/C++ and the pinned model. Set GEMMA_HEAD_GGUF or pass the model explicitly in an independent checkout.

```sh
./evaluator --bits 5 --group 32 --seed 2 --split short --out /tmp/head-dev-generation
./evaluator --bits 5 --group 32 --seed 2 --split storage --out /tmp/head-storage-confirmation
python3 bound_qa.py
```

Both frozen prompts have already appeared in this exploration. A clear comparison can propose using short alone and then confirm on storage, with a fresh hidden prompt reserved for physical promotion. Do not optimize on the official acceptance inputs. Freeze the source identities and raw oracle separately from candidate-proposed parameters. Reading the published sweep table is sufficient to reproduce the report, while new candidate scoring requires the live evaluator.

The Antigravity CLI (Gemini 4 Neon Low) independently proposed conservative signed endpoints, inclusive group retention and runner-up counterexamples. The coordinator implemented and tested this replay and the partial RTL. Provider metadata in provider.json identifies the native receipt.
