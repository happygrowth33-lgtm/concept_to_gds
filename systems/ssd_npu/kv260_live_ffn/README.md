# KV260 live Gemma FFN experiment

The intended measurement is warm, complete Gemma 3 270M Q8_0 inference with an FFN operation carried out by the programmable logic and its result consumed by the running model. The [frozen comparison contract](contract.json) pins the model, prompts, reference token IDs, output bytes, request timing boundary and evidence needed for hardware attribution.

| Scope | Existing reference | Current campaign |
|---|---|---|
| Full model with output-head acceleration | Earlier two-HP KV260 measurement, 11.383 delivered output tokens/s | [15 exact cases, 3.475 delivered output tokens/s vs matched CPU 3.131](head-only/pinned/independent.json). Paired gain 10.52%. |
| Layer-0 FFN gate/up, B8/L4 | [Standalone RTL and physical route](../kv260_ffn_fixes/README.md) | Awaiting board qualification |
| Full model with FFN acceleration | Independently checked prefill scores and cycle counts from the earlier experiment | Awaiting timed execution, hardware counters and evidence of consumption |

Within a round, the primary rate is 32 delivered tokens divided by the sum of the elapsed times for the short and storage prompts. Compare the control and candidate within each round. Prefill time, time to first token, post-first-token rate and raw FFN kernel measurements each have their own denominator.

The hardware operator supplied the [acquisition procedure and measurement settings](board-setup/acquisition.md). The [staged hashes](board-setup/staged-hashes.txt) identify transfer inputs. The [first attempt](board-setup/first-attempt.json) ended before image loading.

A [CPU startup diagnostic](cpu/README.md) records exact outputs and a wide spread in throughput. The [CLI ledger](review/cli-usage.json) accounts for six identified engineering calls, including a denied first audit attempt. It reports 130,460 tokens with provider-specific cache conventions. The three Claude reviews have a combined list valuation of $0.4449788. Actual charges and Antigravity valuation are unknown.

The [independent acceptance suite](review/acceptance/README.md) includes raw-record replayers and negative controls. On frozen captures of the two target projections, 139,264 of 139,264 values satisfy the declared native FP32 tolerance. This is a CPU-side check of the numerical model. Separate tests are required for the exact Q40 device results and their consumption by live inference.
