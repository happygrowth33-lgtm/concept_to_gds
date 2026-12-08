# Gen3b physical converter comparison

All **20 physical KV260 requests** completed and delivered the 320 expected token IDs and exact response bytes. The Gen3b trial varied scalar versus NEON conversion with QKV offload disabled and 17 prefill FFN layers offloaded. Each arm completed qualification and holdout checks. The timed cohort is **diagnostic_contended**. A pre-request sample exceeded the quiet-window threshold, so this series supplies no qualified performance pair or new canonical baseline. [Terminal and environment receipt](physical.json) · [Original summary with private location omitted](summary.json)

| Three-round median | Scalar conversion | NEON conversion |
| --- | ---: | ---: |
| Prompt-to-final delivered tokens/s | 9.368721 | 9.558506 |
| Post-first-token decode tokens/s | 13.696340 | 13.687211 |

Each round interleaved the two arms on the 6-token short and 28-token storage prompts. Delivered rate divides the 32 output tokens by the sum of both client elapsed times. Decode rate divides the 30 feedback tokens by the sum of elapsed time after each first output. Medians use all three rounds. Qualification and holdout requests are excluded from these rates. Round 1 NEON/storage was the only noisy primary request. Its 0.752-second pre-request sample measured **0.56818 busy cores on CPUs 0–2**, above the maximum 0.15. The round remains visible in the table. This sample establishes the benchmark rule violation; it does not assign a cause to the timing variation. [All 20 observations in execution order](requests.jsonl)

| Round | Scalar delivered | NEON delivered | Scalar decode | NEON decode | Quiet pair |
| --- | ---: | ---: | ---: | ---: | --- |
| 1 | 9.355 | 8.233 | 13.696 | 13.393 | No |
| 2 | 9.369 | 9.559 | 13.696 | 13.687 | Yes |
| 3 | 9.379 | 9.568 | 13.714 | 13.701 | Yes |

**Physical scope.** Six qualification requests covered short, storage and the 19-token holdout for each arm. Twelve timed primary requests covered short/storage. Two additional timed holdouts brought the holdout total to four and the request total to 20. The observed worker pool used three workers pinned individually to CPUs 0–2 with polling disabled. The fixed runner used three prefill and decode workers, a userspace CPU governor and 1,333,333 kHz; endpoint observations confirmed this CPU frequency and a 99,999,999 Hz PL0 reference. Before/after package versions matched, with no package event during the trial. Gen3b ran with libc6 **2.35-0ubuntu3.18**. Historical KHH2 timing ran with **2.35-0ubuntu3.13** and a different accelerator configuration. Temperatures in the receipt are endpoint samples. [Hashes and conditions](physical.json)

**Correctness and closure.** Each request provided 17 certified head calls across warmup, first output and 15 feedback outputs, with zero errors or fallback. Across both arms, the recorded FFN transport completed 884 tiles, produced 24,231,936 signed outputs, and returned 193,855,488 bytes with 757,248 successful write responses, zero faults and zero PIO words. Qualification enabled native checking for 7,380,992 signed outputs. Independent offline revalidation checked the original per-request logs and replayed their recorded checks against the frozen token and response-byte oracles. That replay did not recompute the private model arithmetic. Both devices were quiescent, with zero pending work, at entry and exit. The invocation journal confirmed workload exit 0 and successful restoration of the starter image. [Fixed short/storage oracle](../../../gemma_board/evidence/ollama.json) · [Fixed holdout oracle](../../../kv260_max_campaign/evidence/replay/holdout.json)

**Replay.** The public verifier checks all 20 records against the two frozen oracle files, reconstructs all round rates and medians, and checks the recorded worker, DMA, contention and closure fields. The optional extractor compares the public projections against all 155 original file hashes if the private collection is available. The original verification SHA-256 is `7f7557e413799219fbd468f5bac0f381f85e27ca50d145294b46718653c90c6e`. [Offline verifier](verify.py) · [Collection projection](extract.py)

```sh
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
python3 -B extract.py /path/to/gen3b-collection
```
