# KV260 live Gemma FFN experiment

The KV260 executed Gemma 3 270M Q8_0 with a real layer-zero prefill FFN and output head in programmable logic. The same-image A/B reached 3.4314 versus 3.4248 median delivered output tokens/s. The three paired changes had a median of −0.1316%, below the +3% promotion threshold. The [measured experiment](combined/README.md) records the scope, timing, bitstream and hardware return values. The [frozen comparison contract](contract.json) pins the model, prompts, reference token IDs, output bytes, request timing boundary and evidence needed for hardware attribution.

| Scope | Existing reference | Current campaign |
|---|---|---|
| Full model with output-head acceleration | Earlier two-HP KV260 measurement, 11.383 delivered output tokens/s | [Three pinned workers, 9.285 vs 6.978 delivered tokens/s, +33.14% paired](head-only/three-workers/independent.json). [Four workers, 3.475 vs 3.131, +10.52% paired](head-only/pinned/independent.json). |
| Layer-0 FFN gate/up, B8/L4 | [Standalone RTL and physical route](../kv260_ffn_fixes/README.md) | 217,088 actual Q40 readback words were independently recalculated including the held-out prompt. |
| Full model with FFN acceleration | Independently checked prefill scores and cycle counts from the earlier experiment | 17 exact requests on the combined image, 6 scored accelerated requests, both native projections bypassed during prefill. |

Within a round, the primary rate is 32 delivered tokens divided by the sum of the elapsed times for the short and storage prompts. Compare the control and candidate within each round. Prefill time, time to first token, post-first-token rate and raw FFN kernel measurements each have their own denominator.

The hardware operator supplied the [acquisition procedure and measurement settings](board-setup/acquisition.md). The [staged hashes](board-setup/staged-hashes.txt) identify transfer inputs. The [first attempt](board-setup/first-attempt.json) ended before image loading.

A [CPU startup diagnostic](cpu/README.md) records exact outputs and a wide spread in throughput. The [CLI ledger](review/cli-usage.json) accounts for six identified engineering calls, including a denied first audit attempt. It reports 130,460 tokens with provider-specific cache conventions. The three Claude reviews have a combined list valuation of $0.4449788. Actual charges and Antigravity valuation are unknown.

The [independent acceptance suite](review/acceptance/README.md) includes raw-record replayers and negative controls. On frozen captures of the two target projections, 139,264 of 139,264 values satisfy the declared native FP32 tolerance. This is a CPU-side check of the numerical model. Separate tests are required for the exact Q40 device results and their consumption by live inference.

**Why the head-only rate changed.** Pinning three workers to CPUs 0–2 leaves core 3 for Linux. In the same-boot one-request CPU sweep the best of the four pinned settings used three workers at 8.431 tokens/s. Four workers delivered 3.617 tokens/s with greater aggregate runnable wait. On the full two-prompt, three-round head-versus-CPU comparison at 213⅓ MHz, the three-worker FPGA rate reached 9.285 tokens/s against 6.978 for its matched CPU control. The December 6 result of 11.383 used another boot and worker policy. The 125 MHz FFN extension was measured with four workers only. [Scheduler observations and timing boundary](cpu/README.md).
