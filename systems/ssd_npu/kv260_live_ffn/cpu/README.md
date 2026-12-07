# CPU acquisition

The startup diagnostic contains eight requests whose token IDs and delivered bytes match the frozen oracle. Six timed requests cover the three short/storage rounds. The measured rates span 1.030–2.571 delivered tokens/s. The board operator identified the starter image and a 1.333 GHz CPU setting at startup. An OS upgrade process occupied approximately one core and the first instrumented request exceeded its 100 s timeout. Clocks and system load were not sampled for every request. They do not qualify as the FFN speedup denominator. The seventh request exercises the held-out prompt. The eighth exercises the profiling client with its instrumentation disabled.

Run `python3 check_cpu.py cpu/startup-diagnostic.jsonl` from the live FFN archive to independently recalculate these values. Each timed round sums two application elapsed times and 32 delivered tokens. Pooled post-first-token throughput uses 90 outputs after the six first tokens.

The separate [one-token prefill microprofile](prefill/checked.json) contains 108 instrumented matrix operations per prompt across warmup and prefill, each with four workers' counters. Run `python3 check_prefill.py cpu/prefill` to recompute phase coverage, oracle agreement and operator wall-time envelopes from the filtered timestamps. Layer-zero gate/up occupied 48.068 ms (six positions) and 72.020 ms (28 positions). All 54 FFN projections during those prefill phases summed to 1,233.990 ms and 1,789.338 ms. The corresponding single instrument-disabled application prefill observations were 10,066.616 ms and 10,490.021 ms. These one-output diagnostics have different clocks, OS conditions or measurement scope from future matched FFN hardware runs. The operator envelopes alone establish no offload speedup.

The [pinned four-thread rerun](prefill-pinned/checked.json) repeats single-output prefill on the starter image with the software thread pool affinitized. Profiling changes wall time, so use the operator envelopes to localize cost. Validate with `python3 check_prefill.py cpu/prefill-pinned`. Both one-output experiments are separate from the three-round 16-output application test.

The same-boot [scheduler diagnostic](scheduler/checked.json) used the short six-position prompt and 16 outputs with equal batch/decode thread counts. Each completed setting has one request. The timer measures application output delivery. Runnable wait sums per-thread Linux schedstat differences sampled over the **whole process**, including startup. It can exceed elapsed time and should not be subtracted from the inference duration.

| CPU pool | Delivered output tok/s | Sum of sampled runnable wait (s) |
|---|---:|---:|
| Default 4 | Timeout, 45.12 s process observation | 41.9630 |
| Pinned 1 | 3.0715 | 0.0061 |
| Pinned 2 | 5.8942 | 0.0051 |
| Pinned 3 | 8.4307 | 0.0242 |
| Pinned 4 | 3.6170 | 3.6467 |

Recompute with `python3 check_scheduler.py cpu/scheduler/samples.jsonl`. This experiment quantifies contention under the observed boot and load. It does not identify every contributor to the December 6 historical throughput.
