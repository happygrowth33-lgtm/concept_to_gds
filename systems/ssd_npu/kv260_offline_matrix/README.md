# KV260 offline architecture experiments

The product target is exact greedy inference on Gemma 3 270M Q8_0, warm and batch one. The physical reference is the earlier two-port 213⅓ MHz KHH1 run at **11.383 delivered output tokens/s**. Its metric includes prefill and output delivery. The current campaign covers models, RTL simulation, mapping and Vivado reports. Only the [earlier board trial](../kv260_max_campaign/README.md) has a measured application rate.

| Study | Observable and units | Evidence |
|---|---|---|
| Architecture hypotheses | Human-readable reviews of four-port output projection, FFN and KV attention; Claude corrected the first interpretation of KV tile length | [Claude](discussion/claude.txt), [correction](discussion/claude-correction.txt), [Antigravity](discussion/antigravity.txt) |
| Head, gate/up, down, QKV and O | Q8_0 bytes moved, MAC count and ideal lower bound per decoded token across two transport configurations | [Frozen assumptions](analytic/spec.md), [105-scenario kernel CSV](analytic/kernels.csv) |
| Attention cache and tiles | Four query heads sharing one KV head, 15 local layers with a 512-token window and three global layers. Tiles of 32, 64 and 128 mean cached positions within a decode step | [960 scenarios](analytic/attention.csv) |
| Independent physical calibration | The 200 MHz head counters calibrate a two-port prediction; the 213⅓ MHz observation provides a held-back cross-check | [Reviewer’s replay](review/results.json), [scope and counterdefinitions](review/README.md) |

GB denotes 10⁹ bytes. One MAC denotes one scalar multiply-accumulate. The expression max(bytes/bandwidth, MAC/rate) gives an idealized **minimum** duration when overlap is perfect. Four-port transfer efficiency, available DSP operations per cycle, contention, softmax cost, and the fraction of CPU service replaced depend on the implementation. A buffer-capacity pass only establishes a storage bound. Use the independent reviewer’s interpretation when comparing the analyst’s projections.

This sweep varies actual traffic volume, assumed bandwidth and sustained arithmetic separately. The independent checker replays all 1,065 rows. The archived matrix was built against the [earlier physical calibration](analytic/review-input.json); the [final cross-check](review/results.json) verifies the resulting CSVs. The four-port counterfactual converts the earlier request timings to **12.620 end-to-end tokens/s if 10 GB/s is sustained**, with a paired +10.83% versus the measured two-port configuration; at 12.8 GB/s it yields 13.274 tokens/s and +16.58%. These results assume the same CPU residual and request cost. [Raw scenario inputs and output](product-rate/comparison.json).

## Integrated four-port FPGA timing

A complete KHH2 image for the K26 met **200 MHz** in Vivado 2022.2 after routing. Worst setup slack was **+0.296 ns**, hold **+0.011 ns**, and the pulse-width slack was **+1.000 ns**. All 38,868 routable nets completed, with 0 routing errors. The design used 27,505 LUTs, 17,282 FFs, 9 DSPs, 8 block-RAM tiles and 0 URAM. Nine DSP pipelining advisories remain. The full top contains four HP memory readers and four head tiles. A fresh behavioral regression checked 1,024 sampled rows, 512 ranked score/token pairs and 128 checksums. [Simulation transcript](physical/khh2-img-04-offline/rtl-check/sim.log). Its end-to-end tokens/s, actual DDR bandwidth and power on the board remain unknown.

[200 MHz build and STA](physical/khh2-img-04-offline/route-summary.json) · [Vivado timing](physical/khh2-img-04-offline/timing.rpt) · [source bundle](physical/khh2-img-04-offline/project-source.tar.gz) · [firmware, DTBO and shell descriptor](physical/khh2-img-04-offline/firmware.tar.gz) · [local checkpoint identifiers](physical/khh2-img-04-offline/checkpoints.sha256).

The full-top MMCM sweep tested ten frequencies on the same routed placement. **208.696 MHz was the highest tested setting with positive setup, hold and pulse slack** (+0.088, +0.011 and +0.896 ns). The next tested setting, 213⅓ MHz, missed setup by 0.016 ns; 240 MHz missed by 0.536 ns. Six points passed. The selected bitstream differs from the 200 MHz reference. This sweep measures STA on the full FPGA design and has no board execution. [Per-frequency reports](physical/khh2-clock-sweep/summary.json) · [Vivado table](physical/khh2-clock-sweep/sweep.tsv) · [208.696 MHz firmware](physical/khh2-clock-sweep/firmware.tar.gz).

## Compute width and product-rate scenarios

The isolated INT8 tree ran RTL simulation and generic UltraScale+ mapping for 16–512 lanes. Its reported DSP, LUT and FF use applies to that arithmetic block. Full-top timing, DDR stalls and scale conversion determine realized throughput. The two historical full-top reports measure 30.04 and 29.78 useful MAC/cycle at 200 and 213⅓ MHz respectively. [Source and lane sweep](capacity/README-capacity.md) · [mapping results](capacity/mapped-int8.csv) · [prior physical calibration](capacity/head-calibration.csv).

The counterfactual product-rate report replaces only the measured head interval in each existing request. It preserves prefill and CPU residuals unless an explicit scenario changes these terms. The separate older CPU profile illustrates an FFN budget and uses different software. [Per-request scenario report](product-rate/comparison.json).

## RTL and Vivado evidence

The projection rows replay actual Gemma activation captures against an independent exact arithmetic oracle across Icarus and Verilator. All **5,632 distinct outputs and 45,056 comparisons** passed against that arithmetic oracle. Comparison with the captured CPU float32 reduction was bitwise exact for 1,574 of 5,632 final values. Full-model propagation and greedy output identity require a separate check. The artifact manifest includes stimulus generation, RTL, bounded formal checks and primitive-count reports for one, two and four lanes. The archived 242 KiB callback data contains activations/results. The replay generates weight vectors locally from the pinned GGUF. [Projection implementation and replay steps](projections/README.md) · [SHA-256 manifest](projections/SHA256SUMS).

The layer-0 software substitution then inserted the reference fixed-point projection outputs into the live CPU inference graph. The remaining layers ran for 16 generated tokens on each of two prompts. The CPU baseline and substitution produced the same greedy IDs on these traces. An injected zero-output control changed logits, confirming that the replacement reached the model output. This experiment measured numerical propagation. [Shadow replay and limitations](shadow/README.md) · [per-step results](shadow/raw.json).

A separate QK RTL block consumes four query heads against a half-input key vector and returns dot-product scores. Its generated vectors, independent finite-precision oracle, frame error injection, stalls and Yosys mappings cover four and eight input lanes. All 18 archived simulation invocations passed. The score oracle tests defined arithmetic; the input precision must still match a real Gemma layer. The independently executing software attention model includes additional work such as softmax and weighted value accumulation. [QK requirements](qk-datapath/spec.md) · [simulation and primitive reports](qk-datapath/results/metrics.json) · [first failed attempt](qk-datapath/failures/run1-first-attempt.log).

**Real activation precision gate.** On two real Gemma layer-0 traces, V1 (FP16 query and FP32 online reduction) missed the fixed 1e−5 absolute acceptance limit for 33,120 of 36,864 values versus FP32-query dense64, and for 33,602 versus the native CPU path. The separate V2 software compatibility model reproduced all 36,864 native outputs bit for bit and still exceeded the dense64 tolerance. The eight-lane QK RTL reproduced 288 expected score words on captured decode inputs. The half-query design remains unqualified for the original whole-attention numerical target. [Numerical contract, raw activations and replay commands](attention-boundary/README.md) · [fixture and result checksums](attention-boundary/SHA256SUMS).

Standalone Vivado attempt 02 stopped during KHH2 synthesis when the guest kernel killed Vivado for memory exhaustion. Attempt 03 retried the same source with additional guest swap and completed synthesis with zero errors and zero critical warnings. Two exited container helpers prevented Vivado from advancing to routed output in this run. [Synthesis, helper diagnostics and project source](physical/attempt-03/README.md). [Raw kernel diagnostic](physical/attempt-02/memory.txt) · [Vivado log](physical/attempt-02/vivado.log) · [source hashes](physical/attempt-02/sources.sha256).

The initial streamed-attention software and descriptor study reported **three failed requirements** across the canonical accuracy, tail and large-logit stress checks, despite 84 descriptor simulations matching their model. Its 240 synthetic numerical runs and 84 RTL schedules use different acceptance gates. Original evidence and failed requirement IDs are preserved separately from later repairs. [First numerical verdict](attention/first-attempt/summary.json) · [per-case data](attention/first-attempt/matrix_results.json).

The next revision rejects invalid and wrapping descriptors and handles aligned bursts down to 16 bytes. All 96 scheduling testbench cases agree with the software scheduler. Its synthetic numerical gate still rejected tail/NaN padding and large-logit stress cases. A passing canonical accuracy test alone cannot authorize replacement. [Second frozen verdict and original gate IDs](attention/second-attempt/summary.json) · [source and execution hashes](attention/second-attempt/artifacts.sha256).

The FP64-accumulating software variant kept the same synthetic vectors and passed its dense64-reference gates on 240 runs, with one final FP32 rounding. The original streaming-float32 algorithm still fails. A separate sequential FP32 oracle differs from dense64 by up to 4.2212e−5, larger than the sum of the simultaneous 1e−5 and 5e−6 tolerances. Passing the mathematical-reference checks therefore does **not** establish both original oracle guarantees or the native Gemma contract. This wider arithmetic has no routed datapath or board rate. [Frozen synthetic evidence, corrected interpretation and executable replay](attention/wider-accumulator/README.md).

The direct-I/O projection kernel run reached physical optimization. Its first default router was stopped after 1,744.48 s without a completed route. The archived intermediate placement slack cannot qualify a clock. [Source, constraints and tool output](physical/projection-ooc-default/stdout.log).

The registered eight-lane QK kernel routed all 21,751 nets. At 200 MHz its own register paths missed setup by **2.555 ns** and hold by **0.185 ns**. The launch/capture wrapper also has an external input hold violation. All four tested periods from about 150 to 250 MHz failed timing. QK alone used 13,615 LUTs, 13,080 FFs and 32 DSPs. The limiting setup path runs from the key-word counter to the query-register clock enable, which identifies a concrete redesign target. The job took 384 s. [Standalone route, source, translated constraints and checksums](physical/khh2-ooc-qk8-registered-01/summary.json) · [operator-only timing paths](physical/khh2-ooc-qk8-registered-01/kernel-sweep.tsv).

The four-lane projection kernel routed **25,859 of 25,859 nets** with zero routing errors in 479 s. Its internal 200 MHz setup and hold slacks were **−2.608 and −0.083 ns**. The first failing setup path runs from the tile byte counter to a data register. The original operator used 17,206 LUTs, 9,364 FFs and 8 DSPs. All four periods from roughly 150 to 250 MHz also failed timing for this kernel. [Placement, raw timing and resources](physical/khh2-ooc-proj4-registered-01/summary.json) · [operator-only endpoints](physical/khh2-ooc-proj4-registered-01/kernel-sweep.tsv).

A second STA run used each same routed checkpoint at **50, 75, 100 and 125 MHz**. At 125 MHz the QK and projection datapaths met setup with +0.445 ns and +0.392 ns respectively. Both still failed hold on internal register paths, by 0.185 ns and 0.083 ns, with the same deficits at every lower clock tested. These unchanged routes provide no qualifying kernel frequency across the eight tested points. [QK downclock results](physical/khh2-ooc-qk8-downclock-01/slow-clocks.tsv) · [projection downclock results](physical/khh2-ooc-proj4-downclock-01/slow-clocks.tsv).

One bounded QK repair ran Vivado hold optimization on the same routed 125 MHz checkpoint. Vivado modified 50 nets and added 120 buffers. Total hold slack improved from −357.724 ns to −230.033 ns. The worst operator hold slack remained **−0.185 ns**, its setup stayed +0.445 ns, and global hold remained −2.561 ns. All 21,921 nets routed. The attempted repair does not qualify this version for 125 MHz. [Before/after, tool output and checkpoint SHA-256](physical/khh2-ooc-qk8-hold-01/summary.json).

## FFN roofline review

The later FFN study models 180 combinations of token reuse, memory bandwidth, clock, operator scope and source stalls. On the four-engine layer-0 gate/up trace, the original RTL delivered **60.16 useful MAC/cycle** with continuously available input and **44.86 MAC/cycle** with seeded stalls. At an assumed aggregate DDR service of 10 GB/s and 80% acceptance on four 16-byte ports, the bandwidth crossover is **195.31 MHz**. A single read of all 18 layers’ FFN weights would take **11.75 ms at 125 MHz** and **7.52 ms at 200 MHz** under those assumptions. Board inference throughput for this proposed FFN remains unknown. [Roofline, graph and reproducer](ffn-roofline-review/README.md) · [Claude and Antigravity review with numerical corrections](ffn-roofline-review/peers/README.md).

## Agent usage

**212,537,008 known engineering tokens** are attributable to the original offline matrix campaign, including 210,565,890 reported cache reads. The Codex cutoff is 2026-12-06T15:00:21.000Z. Provider receipt ranges vary by task.

| Provider | Known engineering tokens | Cache reads included | CLI-reported USD from available sessions |
|---|---:|---:|---:|
| Codex | 194,858,538 | 193,945,344 | Unknown |
| Claude | 7,889,523 | 7,421,002 | 4.648379 (QK session only) |
| Antigravity | 9,788,947 | 9,199,544 | Unknown |

The verifier deduplicates native response IDs and adds only the provider-specific nonoverlapping components. Reused context is counted on each call that reads it. The QK CLI valuation is reported by the tool. Actual account charges, subscription allocation, and true total campaign dollars are unknown. The first standalone Antigravity product-rate call was denied file access and its usage is included. [Sanitized receipts](usage) · [QK valuation](usage/claude-qk-implementation.json).

The later FFN review has a separate meter for its six provider calls (64,786 engineering tokens). [FFN receipts and cost basis](ffn-roofline-review/peers/usage.json).

## Reproduction

Run `python3 systems/ssd_npu/kv260_offline_matrix/verify.py` in this checkout. The verifier checks file digests, rebuilds the analytical rows, and recomputes the physical-reference analysis from the archived raw board records in a temporary directory. Future stages have separate run commands and evidence boundaries.
