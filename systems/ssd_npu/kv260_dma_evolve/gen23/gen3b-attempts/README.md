# Gen3b quiet repeat and prefill stage timing

On the same Gen3b image, NEON result conversion improved prompt-to-final delivered rate by a **median paired 2.221%** in the clean repeat. It reduced time to first token (TTFT) in all three rounds for both prompts. The measured conversion savings tracked the TTFT savings within about 0.32 ms for the median pair. The post-first change varied in sign. This comparison isolates the converter on Gen3b. It provides no head-to-head result against KHH2 or the resident decoder. [Original attempt](../gen3b-physical/README.md) · [Repeat and shared input provenance](control.json)

| Attempt | Scalar delivered | NEON delivered | Scalar post-first | NEON post-first | Paired qualification |
|---|---:|---:|---:|---:|---|
| 01, original | 9.368721 | 9.558506 | 13.696340 | 13.687211 | Diagnostic. Round-1 NEON/storage exceeded the quiet limit |
| 02, repeat | 9.371696 | 9.572340 | 13.703748 | 13.704714 | Quiet across all 12 primary requests |

Rates are tokens/s. Each arm’s median covers three rounds. In each round, delivered rate pools 32 tokens over the combined short and storage elapsed times. Post-first rate pools 30 tokens over the combined elapsed-minus-TTFT intervals. The prespecified NEON-over-scalar paired delivered changes in attempt 02 were **+1.973%, +2.221%, +2.254%**. Post-first changes were **−0.106%, +0.100%, +0.209%**. The paired statistic is the median of the three within-round changes. The two attempts are scored separately.

## Where the quiet repeat saved time

Times are milliseconds per request. Each arm column is its three-round median. The savings column is the median of the three matched **scalar time minus NEON time** differences. A difference of marginal medians can give a different value. The tail contains 15 feedback tokens.

| Prompt | Stage | Scalar | NEON | Paired savings |
|---|---|---:|---:|---:|
| Short, 6 inputs | TTFT | 272.651 | 260.248 | **12.384** |
| | FFN signed-result conversion | 15.799 | 3.435 | **12.376** |
| | FFN output copy | 23.450 | 23.424 | 0.004 |
| | FFN device | 30.145 | 30.149 | −0.002 |
| | 15-token tail | 1,085.658 | 1,086.095 | 0.988 |
| Storage, 28 inputs | TTFT | 952.381 | 893.392 | **58.677** |
| | FFN signed-result conversion | 73.831 | 15.504 | **58.359** |
| | FFN output copy | 107.474 | 107.511 | −0.037 |
| | FFN device | 124.812 | 124.842 | −0.030 |
| | 15-token tail | 1,103.490 | 1,102.932 | 0.557 |

Short TTFT savings were 12.384, 12.900 and 12.105 ms; storage savings were 55.987, 59.093 and 58.677 ms. The short post-first differences were −1.046, +0.988 and +4.013 ms per **entire 15-token tail**. Storage tail differences were −1.270, +1.193 and +0.557 ms. Under NEON, the median measured hardware-head ioctl span over those 15 decode calls was 419.489 ms short and 419.588 ms storage. CPU body work and remaining client/sampler work during decode are not individually timed by these records. [Per-round metrics and matched differences for both attempts](stage-analysis.json)

For a subsequent Gen3b prefill experiment, the remaining signed-result output copy is a measurable target: **107.511 ms** on storage under NEON, alongside **124.842 ms** of FFN device time. Short uses 23.424 ms for that copy. Neither prompt shows a repeatable copy saving from the converter change. Weight staging under NEON took 39.267 ms short and 39.436 ms storage. The independent graph-publication copy into the gate/up tensors took 0.420 ms short and 2.812 ms storage. Accelerating the signed-result conversion again could only address the measured 3.435/15.504 ms still spent in that stage before accounting for integration effects. Eliminating the DMA return/copy or predicting a full-image gain would require a new experiment.

## Scope and replay

Both attempts used identical pinned program, inputs, drivers, model, libraries, oracles, arm schedule and libc6 2.35-0ubuntu3.18. Each completed 20 requests (320 exact token IDs and response bytes), including two qualification and two timed holdouts. Workers were pinned to CPUs 0–2, with three threads for prefill/decode and polling disabled. Attempt 02 entered after three consecutive maintenance-free load1 samples below 0.25. Its quiet verdict uses a 0.75-second sample **before** each primary request. The original’s single 0.56818-busy-core window remains included as diagnostic. Both workloads exited successfully and restored the starter.

The extractor joins each original stderr log to its per-request SHA-256. Across both attempts, 24 timed search requests have original `PFL_LAUNCH`, `PFL_RETURN`, `PFL_ROLE_TIME` and `KHH_DMA` stage totals. Each short request has 17 actual FFN prefill tiles, each storage request 68. QKV offload is disabled. Conversion time covers the signed-Q40 output-to-FP32 conversion. Output-copy time is the separately reported `out_copy_ns` field in the PFL return. It lies within the kernel/ioctl envelope. Device, return, input prep, role-wall and submission scopes overlap; their totals must not be added. The hook records cold weight staging and input activation quantization on the first tile of each layer, and publishes gate/up results separately. The data give per-request accumulated timing, not per-token decode latency distributions, a hardware explanation for every stall, or independent bandwidth limits. [Per-request counter sums](stage-totals.jsonl) · [Repeat requests and quiet samples](attempt02-requests.jsonl)

Run the first two commands in this directory for the public replay. The third checks both original private 155-file collections and reconstructs every published input field and primary stage sum. The original repeat verifier was also freshly replayed against the frozen native token/byte oracles and device logs. Its SHA-256 is `e327ba12ebcf089ccb3e8e827ee1bcfab4823dcdf73ca96c88a8dc3cd82b031f`.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B analyze.py --check
python3 -B extract.py /path/to/board
```
