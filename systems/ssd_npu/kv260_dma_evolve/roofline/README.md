# Model boundary and calibration registration

The [original system study](original/roofline_audit.json) assumes sustained four-port bandwidth of 11.8 decimal GB/s and 0.15 ms/head additional host latency for one scenario, from 178,257,920 weight bytes per vocabulary-head call. At 200 MHz this predicts 15.107 ms of transfer and 15.257 ms including its assumed host cost. Keep this forecast intact. It predates the physical KHH2 observations. Discussion of a physical ceiling, PASS and modeled end-to-end throughput in the original describes hypothetical implemented compute and sustained memory scenarios. Unimplemented full-token S2/S4 projections do not establish achievable end-to-end rates.

The architecture has 18 layers, but only the first **17** receive full multi-position prefill activations on this execution path. Layer 17 uses the final position and executes its native FFN in the present multilayer offload. Separate DMA and CPU costs for that layer. Warm measured delivered tokens/s divides 16 requested outputs by in-process inference time (including prefill). Application process wall time includes launch, setup/loading and teardown. A freshly launched process may still use the Linux page cache. A device bandwidth measurement uses bytes and fabric cycles and supplies neither time boundary by itself.

## Prespecified calibration

1. Use round 1 of the new certified four-port image, short and storage requests, phases prefill and decode. Exclude warmup, CPU arms and the native shadow. Fit a single throughput parameter as total observed DMA bytes divided by total PL cycles. Separately fit a wall-throughput parameter from total observed DMA bytes divided by observed ioctl nanoseconds.
2. Freeze both coefficients after round 1. Predict fabric cycles and ioctl wall time on rounds 2–3 and on the held-out 19-position request using only their byte counts. Show relative signed residual per request and worst absolute residual. Use the actual observed reference and routed MMCM ratio to convert cycles to time. Keep actual four-port input payload, which includes activation headers, separate from the original weight-only forecast.
3. These tests repeat a full vocabulary scan at one geometry; they test prediction on other inference activations and scheduling windows. They cannot validate bandwidth at other burst sizes, shared ports, memory saturation or other S2/S4 operators. The chip's end-to-end result comes from actual token delivery.

## Measured four-port vocabulary head

The physical run used the KHH2 200 MHz image on the KV260, the measured PL reference of 99,999,999 Hz and the MMCM ratio of 2. All 15 model requests (one native-shadow qualification, 12 timed arms and two held-out) matched frozen output. The six timed FPGA requests processed 96 vocabulary heads. Each head read 178,260,672 bytes. Active fabric sustained 11.99560 GB/s, the driver interval delivered 11.97599 GB/s and userspace observed 11.95785 GB/s. In-process delivered throughput was 10.37569 tokens/s versus 6.91446 CPU, a median paired +49.8093%. After the first token, rates were 16.41760 and 9.14085 tokens/s. [Raw per-request counters](four-port/model/runs.jsonl) · [Rate computation](four-port/device.json) · [Image and runtime checksums](four-port/khh2-command.txt).

Round 1 alone fit 60.10714 B/cycle, equivalent to 12.02143 GB/s. It predicts a 14.82835 ms weight-only scan. The original 11.8 GB/s hypothesis yielded 15.10660 ms. Separately, the userspace fit was 11.97995 GB/s. Worst absolute prediction errors on the five held-back request windows were 3.3941% for fabric cycles and 3.3520% for ioctl wall time. For the 19-position held-out prompt alone the model overpredicted cycles by 0.62285% and time by 0.66246%. All tested prompts have the same vocabulary scan geometry. The hypothesis and fit refer only to this output-head access pattern. The real AGY review agreed on trace testing, and conflated the last single-position FFN with the separate head being calibrated. [Fit observations and all residuals](four-port/calibration.json) · [Provider receipt](../peers/agy-roofline.json).

Reproduce from this directory with `python3 calibrate.py four-port/model/runs.jsonl --clock-hz 199999998`.

Measuring the same tokens from process launch through exit, including weight staging, warmup and teardown, yields **2.82249 tokens/s with the four-port head and 2.67591 on CPU**. These fresh processes share an uncontrolled Linux page cache. Durations measured by the in-process application timer and after-first-token intervals are listed separately above. [Independent oracle and timing replay](head_cohort.py) · [All per-round boundaries](four-port/host-boundaries.json).

## Adjacent physical two-port and four-port sessions

The same 3-worker image test at 200 MHz ran sequentially on the four-port firmware and then the two-port firmware. Complete inference time, time after the first token, and full process lifetime show different gains. The CPU controls indicate host variation between sessions. Each firmware used its own Linux runtime. Within-session CPU comparisons were interleaved. A cross-session change is descriptive.

| Quantity | Two ports | Four ports |
|---|---:|---:|
| Fabric bandwidth, GB/s | 6.36701 | 11.99560 |
| Userspace ioctl bandwidth, GB/s | 6.35810 | 11.95785 |
| Mean fabric time per head, ms | 27.99735 | 14.86051 |
| In-process delivered tokens/s | 9.08293 | 10.37569 |
| After-first tokens/s | 13.32608 | 16.41760 |
| Fresh-process tokens/s | 2.79668 | 2.82249 |
| CPU control, in-process tokens/s | 6.95454 | 6.91446 |

Both cohorts independently reproduced all 15 expected outputs and 16 device-certified token decisions per FPGA request, including the held-out prompt. [Two-port acquisition](two-port/model/runs.jsonl) · [Two-port time boundaries](two-port/host-boundaries.json) · [Cross-session deltas](head-comparison.json).
