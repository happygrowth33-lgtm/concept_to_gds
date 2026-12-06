# KV260 offline architecture experiments

The product target is exact greedy inference on Gemma 3 270M Q8_0, warm and batch one. The physical reference is the earlier two-port 213⅓ MHz KHH1 run at **11.383 delivered output tokens/s**. Its metric includes prefill and output delivery. The current campaign covers models, RTL simulation, mapping and Vivado reports. Only the [earlier board trial](../kv260_max_campaign/README.md) has a measured application rate.

| Study | Observable and units | Evidence |
|---|---|---|
| Architecture hypotheses | Human-readable reviews of four-port output projection, FFN and KV attention; Claude corrected the first interpretation of KV tile length | [Claude](discussion/claude.txt), [correction](discussion/claude-correction.txt), [Antigravity](discussion/antigravity.txt) |
| Head, gate/up, down, QKV and O | Q8_0 bytes moved, MAC count and ideal lower bound per decoded token across two transport configurations | [Frozen assumptions](analytic/spec.md), [kernel CSV](analytic/kernels.csv) |
| Attention cache and tiles | Four query heads sharing one KV head, 15 local layers with a 512-token window and three global layers. Tiles of 32, 64 and 128 mean cached positions within a decode step | [96 scenarios](analytic/attention.csv) |
| Independent physical calibration | The 200 MHz head counters calibrate a two-port prediction; the 213⅓ MHz observation provides a held-back cross-check | [Reviewer’s replay](review/results.json), [scope and counterdefinitions](review/README.md) |

GB denotes 10⁹ bytes. One MAC denotes one scalar multiply-accumulate. The expression max(bytes/bandwidth, MAC/rate) gives an idealized **minimum** duration when overlap is perfect. Four-port transfer efficiency, available DSP operations per cycle, contention, softmax cost, and the fraction of CPU service replaced depend on the implementation. A buffer-capacity pass only establishes a storage bound. Use the independent reviewer’s interpretation when comparing the analyst’s projections.

## Reproduction

Run `python3 systems/ssd_npu/kv260_offline_matrix/verify.py` in this checkout. The verifier checks file digests, rebuilds the analytical rows, and recomputes the physical-reference analysis from the archived raw board records in a temporary directory. Future stages have separate run commands and evidence boundaries.
