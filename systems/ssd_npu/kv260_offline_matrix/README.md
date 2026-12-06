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

## Agent usage

[Sanitized provider receipts](usage) contain engineering input, cache, output and thinking as reported for uniquely scoped tasks. The verifier deduplicates response IDs and avoids adding cache-read or thinking subsets twice. Actual charges, subscription allocation and gaps in coverage remain unknown. The initial standalone Antigravity product-rate call was denied file access; its usage is still included. The deterministic replay uses the Codex worker’s archived calculation.

## Reproduction

Run `python3 systems/ssd_npu/kv260_offline_matrix/verify.py` in this checkout. The verifier checks file digests, rebuilds the analytical rows, and recomputes the physical-reference analysis from the archived raw board records in a temporary directory. Future stages have separate run commands and evidence boundaries.
