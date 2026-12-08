# Cacheable DMA result buffer on Gen3b

A cacheable, kernel-owned DMA result buffer increased median paired prompt-to-final throughput by **3.6414%** on the qualified KV260 Gen3b image. All three paired delivered changes were positive (+3.6344%, +3.7359%, +3.6414%). Median paired post-first-token throughput changed by **−0.0442%**. The largest observed change in the request counters was the time spent copying the accelerator result back to the caller. [Measurements and all 12 timed request rows](measured-results.shareable.json)

| Median over three rounds | Stock coherent result | Cacheable result |
| --- | ---: | ---: |
| Delivered tokens/s, short and storage combined | 9.56525 | 9.91869 |
| Post-first tokens/s, short and storage combined | 13.70346 | 13.70019 |
| Short prompt time to first token | 260.85 ms | 239.53 ms |
| Storage prompt time to first token | 894.64 ms | 796.66 ms |
| Short prompt result copy / sync-inclusive readback | 23.54 / 0.047 ms | 1.74 / 0.263 ms |
| Storage prompt result copy / sync-inclusive readback | 107.90 / 0.175 ms | 6.76 / 1.131 ms |

The stock and cacheable modules ran the same firmware, model, NEON conversion and user runtime. Both used 17 FFN offloads, zero QKV offloads, three workers on cores 0–2, polling disabled and 16 generated tokens. The PL clock measured 99,999,999 Hz. Both arms used glibc 2.35-0ubuntu3.18. The candidate allocates a kernel-private 256 KiB streaming DMA result buffer and transfers ownership between CPU and device at each command. Both arms copied 3,342,336 result bytes on the six-position short prompt and 15,597,568 on the 28-position storage prompt. This measurement covers the Gen3b image and that software profile. [Build and source digests](build-evidence.shareable.json)

Three paired rounds ran stock/cacheable, cacheable/stock, stock/cacheable. Each exposure included three traced qualification requests, two timed requests and one untraced 19-position holdout. All 36 requests completed, 12/12 timed windows qualified as quiet, and the starter image was restored after each of six exposures. The qualification oracle checked 22,142,976 signed Q40 values. The evidence review rehashed all 476 original files (197,569,151 bytes), verified the terminal and assessment hashes, and matched every published prompt row against the original assessment.

For each round, the delivered score divides 32 tokens by the two prompts' total elapsed seconds. The post-first score divides 30 tokens by the sum of elapsed time after the first token. Percentage changes are the median of the three within-round ratios. Run `python3 verify.py` with Python 3.10+ to recompute the scores and stage medians, and check both original receipt hashes and all six module source hashes. Independent arithmetic uses the published elapsed and first-token times. Raw trace and host-environment files remain private.

The measured candidate came from source revision `c388c67deb7c7285fdcc6d51a15ef97934347ad2`. The archived kernel-module sources match every generated source digest in the pretrial build receipt. On Linux with the target kernel build tree installed, `make -C module module` builds the module. [Measured kernel implementation](module/pfl1.c) · [DMA ownership transitions](module/output_epoch.inc)
