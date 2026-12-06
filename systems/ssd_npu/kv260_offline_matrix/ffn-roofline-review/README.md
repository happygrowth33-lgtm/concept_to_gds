# KV260 FFN timing repair and bandwidth roofline

A hold-clean 125 MHz implementation is a reasonable first target for the four-engine gate/up projection. At 6.75 GB/s aggregate DDR, an ideally fed 125 MHz design already reaches the modeled 7.52 ms lower bound for one token across 18 layers. Raising the common clock to 200 MHz changes that floor by **0 ms**. If DDR can deliver 10 GB/s, 125→200 MHz saves **1.27 ms** on gate/up. At 12.8 GB/s it saves **2.38 ms**. The observed three short requests require a net saving of **2.163 ms per replaced decode forward** to raise end-to-end throughput by 3% in all three.

![Four-engine FFN roofline and clock sensitivity](roofline.png)

## Gate/up latency across common clocks

The figures are optimistic, perfectly overlapped times for the 18-layer batch-one gate/up boundary, before launches. They include read and result bytes charged to a common aggregate bandwidth. Egress was an always-ready sink in the original RTL test. The following columns use its ideal-source calibration except the last, which uses its independent seeded source stalls.

| MHz | Registered OOC kernel setup / hold, ns | 6.75 GB/s, ms | 10 GB/s, ms | 12.8 GB/s, ms | 10 GB/s with seeded stalls, ms |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | +2.392 / −0.083 | 7.94 | 7.94 | 7.94 | 10.64 |
| 125 | +0.392 / −0.083 | 7.52 | 6.35 | 6.35 | 8.51 |
| 150 | −0.941 / −0.083 | 7.52 | 5.29 | 5.29 | 7.09 |
| 175 | No STA at this period | 7.52 | 5.08 | 4.53 | 6.08 |
| 200 | −2.608 / −0.083 | 7.52 | 5.08 | 3.97 | 5.32 |

The registered OOC route used 17,206 LUTs, 9,364 FFs and 8 DSPs in the four engines. Its wrapper had −2.867 ns hold slack. The 200 MHz kernel setup path from the byte count register to the gearbox data register spent 84.5% of its delay in routing. Lowering the clock fixed setup at 125 MHz and left the internal hold defect. No clock on this grid is qualified for the FFN. The 6.75 GB/s sensitivity is anchored to a separate two-port output-head board run. Four-port FFN DDR service remains unmeasured. The 10 and 12.8 GB/s rows are bandwidth scenarios; the latter is the ideal wire ceiling at 200 MHz.

## Useful work per beat

- Eight original Q8_0 blocks contain 256 weights in **272 bytes or 17 accepted 128-bit beats**. Each block contributes 32 MAC at decode, giving a weight-only intensity of 0.94118 MAC/B and a packed-wire limit of 60.2353 MAC/clock across four ports. Padding each block to 48 bytes changes intensity to 0.6667 MAC/B, increases raw weight traffic by 41.18%, and reduces MAC per transferred byte by 29.17%. A constant 17-beat gearbox schedule or a block-group repack can preserve density while cutting the timing-critical variable route. Any replacement needs arithmetic, ordering, stalls and registered-boundary timing rechecks.
- Measured layer-0 RTL gate/up consumed 2,788,032 input bytes, performed 2,621,440 scalar MAC and emitted 32,768 result bytes. It took **43,574 / 58,433** clocks with ideal / seeded-stall sources. That gives **60.161 / 44.862 MAC per clock** across four engines, or **15.040 / 11.216 per engine**. Payload acceptance was **99.9748% / 74.5521%** of the four 16-byte ports. These are simulator counts. The 128 raw integer multiplier lanes are an arithmetic upper bound ahead of streaming, parsing, scale handling and output.
- For bandwidth ceiling B, common clock f in GHz, acceptance η and calibrated useful MAC/clock P, the model evaluates `B_eff = min(B, 64 f η)`, `AI = MAC / total_shared_bytes` and `R = min(AI × B_eff, P × f)`. Equivalently, duration is the larger of shared-transfer time and MAC service time. P and η are alternative limits on service; they are never multiplied together. The no-stall 10 GB/s wire knee is 156.25 MHz. With 80% acceptance it is 195.31 MHz; with the measured synthetic 74.5521% it is **209.59 MHz**. An independent memory clock would require a separate CDC and FIFO service model.

## Reuse during prefill

Gate/up reads 50,135,040 weight bytes per 18-layer pass. Its logical edges add 639,360 bytes per token, including one 688-byte activation per engine and 4,096 eight-byte results per layer. A hypothetical fused full FFN adds the down projection and reads 75,202,560 weight bytes, plus 92,160 bytes/token for native FP32 inputs and outputs. It assumes local activation, quantization, GELU, gated products and intermediate storage. Their execution and storage costs are outside the lower bound. The implemented projection width is 640. A 2,048-input down operator needs a new datapath or accumulation protocol.

| Tokens sharing one gate/up weight pass | MAC/B incl. edges | 200 MHz, 10 GB/s, calibrated compute floor for batch | Ideal raw 128-MAC/clock sensitivity for batch |
| ---: | ---: | ---: | ---: |
| 1 | 0.929 | 5.077 ms | 5.077 ms |
| 8 | 6.832 | 31.373 ms | 14.746 ms |
| 32 | 21.389 | 125.493 ms | 58.982 ms |

The current tile handles one activation per command. The 8/32-token cases assume new buffering and scheduling that reuse each fetched weight across those activations and can sustain the chosen MAC service rate. At the calibrated 200 MHz service limit the batch costs 3.922 ms per token at either reuse point. Near the raw arithmetic roof it could cost 1.843 ms/token. Extra tokens do not supply free arithmetic. The matrix also records the bandwidth floor when weights must be reread for each token. A decode token depends on its predecessor and cannot use this same-sequence prefill batching assumption.

## +3% with prefill fixed

The short KHH1 trace delivered 16 tokens per request, with one prefill and 15 replaced decode forwards. Elapsed time was 1,111.86–1,114.00 ms, including 194.59–194.78 ms through the first token. A 3% throughput increase needs a 2.9126% reduction in baseline elapsed time. For each short round, the required eliminated CPU stage duration is `PL replacement + elapsed × (0.03 / 1.03) / 15`. All three rounds pass the model boundary when the eliminated CPU stage exceeds replacement by 2.1631 ms/forward. The corresponding stricter margin over each original two-prompt round is 2.7422 ms/forward.

| Boundary and ideal-source scenario | PL fabric floor | 18 serialized command proxy | CPU stage needed for +3%, every short round | CPU stage needed for +3%, every two-prompt round |
| --- | ---: | ---: | ---: | ---: |
| Gate/up, 125 MHz / 10 GB/s | 6.348 ms | 0.708 ms | 9.219 ms | 9.798 ms |
| Gate/up, 200 MHz / 10 GB/s | 5.077 ms | 0.708 ms | 7.948 ms | 8.527 ms |
| Hypothetical full FFN, 125 MHz / 10 GB/s | 9.414 ms | 0.708 ms | 12.285 ms | 12.864 ms |
| Hypothetical full FFN, 200 MHz / 10 GB/s | 7.529 ms | 0.708 ms | 10.400 ms | 10.979 ms |

The 0.039320 ms/command proxy came from the older head ioctl's non-fabric interval. One layer-fused command spans all four engines; 18 launches serve 18 layers. Real FFN staging, cache maintenance, format conversion, shared DDR contention, dense write-back, software dispatch, activation and residual CPU work can increase replacement time. The all-layer gate/up and full FFN CPU times of 13.391 and 19.746 ms were recorded on a different instrumented build. The matching KHH1 CPU stage service remains unknown, so the table is a threshold for a future paired measurement.

At the ideal-source calibration the isolated gate/up latency difference between 125 and 200 MHz reaches the 2.1631 ms short-trace margin only above roughly **12.13 GB/s**. That compares two prospective implementations. The actual CPU→PL decision uses the stage-replacement thresholds above. Either clock requires positive setup and hold on a fresh implementation, sustained four-port bandwidth, and end-to-end output identity on a matched run.

## Reproduce

Run with Python 3, NumPy and Matplotlib. The input directory must contain the archived projections, product-rate and physical evidence. The script discovers the local workspace layout by default.

```sh
python3 roofline.py --evidence /absolute/path/to/kv260_offline_matrix
python3 audit.py
```

roofline-results.json records input hashes, calibrated service, clock evidence, packing, wire knees and trace margins. roofline-matrix.csv contains all 180 clock/bandwidth/batch/service/boundary combinations and their active bounds. The independent audit reconstructs duration from clock and byte counts, verifies every crossover and compares the full-FFN result against the archived mixed-prompt estimate. No board run or implementation run was performed for this analysis.
