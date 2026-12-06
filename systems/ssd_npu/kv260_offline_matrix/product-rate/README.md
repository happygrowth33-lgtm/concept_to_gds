# Offline product-rate counterfactual

Run `python3 build/kv260-max-campaign/offline-matrix/product-rate/comparison.py`
to regenerate `comparison.json` from the archived two-port trial. The
script retains all six measured PL search requests and substitutes only
the measured vocabulary-head ioctl duration. Each request starts with one
timed prefill head call and then makes fifteen timed decode head calls.
The four-port geometry transfers 178,260,672 bytes per head. The model
adds 0.03932 ms per command for the observed two-port non-fabric ioctl
interval. It leaves the rest of the measured request fixed.

| Assumed aggregate payload bandwidth | Head ioctl, ms | Median round E2E token/s | Pooled post-first token/s | Median paired E2E change |
|---:|---:|---:|---:|---:|
| Measured KHH1 213.333 MHz | 26.444 | 11.383 | 16.208 | Baseline |
| 6.75 GB/s | 26.448 | 11.387 | 16.207 | −0.01% |
| 10 GB/s | 17.865 | 12.620 | 18.826 | +10.83% |
| 12.8 GB/s | 13.966 | 13.274 | 20.317 | +16.58% |

The primary rate is the median of three two-prompt round aggregates.
Paired gains divide each predicted round by its own measured baseline.
Small changes to the rounded median and the paired gain can therefore
have different signs when the middle round changes. The post-first
rate pools 90 inter-token intervals and excludes time to the first
token. The 12.8 GB/s case assumes the nominal four-port interface
ceiling becomes usable bandwidth. No case has physical KHH2 evidence.

At a fixed token count, 3% more throughput requires removing
`0.03 / 1.03` of baseline time. For FFN decode-only replacement with
prefill fixed, the eliminated CPU FFN duration per decode forward must
exceed the modeled replacement duration plus that savings margin
spread across the replaced forwards. The model uses 75,202,560 bytes
of Q8_0 weights, and also budgets for native FP32 inputs and results.
A layer-fused plan uses 18 launches and 92,160 host edge bytes per
forward. Three independent projections per layer use 54 launches and
580,608 edge bytes, including duplicate projection input reads.

With 10 GB/s and 0.03932 ms serial command overhead, the optimistic CPU
FFN time required for a 3% gain in every E2E round is 10.979 ms/forward
for the fused case and 12.444 ms/forward for the split case. The
corresponding pooled post-first thresholds are 10.034 and 11.499 ms.
These are lower bounds assuming the FPGA computation fits under the
modeled transfer, with exposed compute, format conversion, GELU and
other scheduling costs still to measure. The old instrumented CPU-only
runtime measured 19.746 ms across FFN gate, up and down. Use that as an
example budget from a separate build. The current KHH1 CPU remainder
lacks an equivalent FFN-only measurement.
