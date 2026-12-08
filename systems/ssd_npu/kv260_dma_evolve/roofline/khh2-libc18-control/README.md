# Physical KHH2 control on libc6 2.35-0ubuntu3.18

The four-port vocabulary head delivered **10.555787 tokens/s** across the two search prompts, with **16.747753 tokens/s** after the first token. The matched CPU arm delivered 7.047498 and 9.356111 respectively. All 14 scored requests passed the quiet-window rule. The median of the three paired delivered-rate gains was **49.79%** for the physical head over its same-image CPU control. This is a current-boot KHH2 control for subsequent benchmarking. [Control receipt](control.json)

| Measurement | KHH2 head | Matched CPU |
| --- | ---: | ---: |
| Search delivered tokens/s, median across three rounds | 10.555787 | 7.047498 |
| Search post-first tokens/s, median across three rounds | 16.747753 | 9.356111 |
| Holdout delivered tokens/s, one request per arm | 10.096458 | 6.839515 |
| Holdout post-first tokens/s, one request per arm | 16.731841 | 9.347958 |
| Holdout time to first token, seconds | 0.688220 | 0.734719 |

The unchanged client interleaved the two arms over 6-token short and 28-token storage prompts for three rounds. Each produced 16 tokens. Per-arm delivered rate is 32 divided by the sum of the two client elapsed times in that round. Post-first rate is 30 divided by their summed elapsed-minus-first-token times. Each rate has its own median; holdout rates use the 19-token prompt separately. Both arms used three prefill and decode workers individually pinned to CPUs 0–2 with polling disabled. The physical arm used the CPU for the model body and KHH2 for the vocabulary head. The matched CPU arm issued zero head DMA calls. [Every request and its timing boundaries](requests.jsonl)

**Exactness and physical closure.** All 15 requests matched the expected prompt IDs, continuation IDs and response bytes, totaling 240 generated tokens. Twelve search requests and two holdouts were scored. The fifteenth was a hardware shadow check with all 17 head calls checked, including warmup. Its observer window lacked a closing sample, and its timing was excluded. Each physical request recorded zero fallback, errors or flagged DMA calls. Each head call read 65,536 rows on each of four ports. The original run passed both four-port fixtures and reported zero pending work at entry and exit, with a 99,999,999 Hz PL0 reference. The boot-scoped service journal confirms successful completion and restoration of the starter image. [Short/storage oracle](../../../gemma_board/evidence/ollama.json) · [Holdout oracle](../../../kv260_max_campaign/evidence/replay/holdout.json)

**Quiet-window evidence.** Three quiet preload checks preceded the run. A CPU3 observer then sampled all four CPUs approximately every 250 ms. Across the 14 scored requests, the largest conservative estimate was **0.084431 competing cores** against a maximum of **0.15**. The calculation subtracts the workload’s CPU ticks, allows ten ticks plus the endpoint acquisition uncertainty, then divides by the wall time. The public rows retain the tick differences, bracketing gaps, uncertainty and environmental checks for independent replay. All scored intervals had sensor coverage, the userspace governor, 1,333,333 kHz on CPUs 0–2, no observed package-management lock and no sampling gap over 550 ms. The maximum observed PS and PL temperatures were 33.57°C and 30.94°C. These conditions bound whole-request averages. Shorter competing bursts and hardware throttling between samples remain unresolved.

**Firmware and environment.** This session ran Linux 5.15.0-1070-xilinx-zynqmp with libc6 2.35-0ubuntu3.18. The head-only img04 firmware SHA-256 is `baccdc8b192613ff22e19d579073371e015ceebf1e1f1e844b13ecd6c9990c9d`. The previous KHH2 result on libc6 .13 belongs to its original series. Gen3b shared this boot and libc .18 but used different firmware and a contended FFN conversion trial. The pending resident decoder has a separate image and datapath. This measurement contains no resident execution or head-to-resident comparison. [Historical KHH2](../four-port/result.json) · [Gen3b physical record](../../gen23/gen3b-physical/README.md)

**Replay.** The public verifier recomputes per-request quiet bounds, exactness, counters, every search-round and holdout rate, and the paired median. The original verifier was separately rerun against all 313 sensor samples and the collected request logs; its report reproduced byte-for-byte at SHA-256 `a88456faebb600619b8aee9ffd22bc5dd4093d7c50c9c36758bbb8d5709e0790`. The optional private-input extractor checks the 52 archived collection files and reproduces the public projections in the original campaign directory layout.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
python3 -B extract.py /path/to/khh2-current
```
