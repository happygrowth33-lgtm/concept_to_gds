# Gemma 3 270M on KV260 at 200 MHz

The tuned Cortex-A53 runs Gemma layers, including attention and MLPs. On each forward pass, both FPGA ports read disjoint halves of the Q8 output embedding (262,144 rows × 640 weights per row) from low DDR. The host validates both hardware top-four lists and accepts the certified global greedy winner. The FPGA produced all 96 measured output selections without triggering the native fallback. Qualification also compared hardware decision versus native full-head computation. Every one of 22 queries, including the independent held-out prompt, matched the pinned external output IDs and bytes. Correctness is workload- and sampling-specific.

| Warm application throughputs | Round 1 | Round 2 | Round 3 | Median delivered tokens/s |
| --- | ---: | ---: | ---: | ---: |
| External tuned CPU | 9.2574 | 9.2687 | 9.2632 | 9.2632 |
| Matched CPU in patched library | 9.2357 | 9.2682 | 9.2133 | 9.2357 |
| FPGA full-vocabulary projection | 11.1998 | 11.2057 | 11.1784 | 11.1998 |

Against the external tuned CPU, the median of the three paired improvements was 20.90%. Against the matched CPU, it was 21.27%. The standalone accelerator averaged 27.95 ms per head in the kernel driver. Its counter-derived rates were 6.385 GB/s and 6.009 GMAC/s. Mean inter-token time for full Gemma fell from 81.76 ms to 63.11 ms, equivalent to 12.23 and 15.85 decode-only tokens/s. The full prompt-to-final-text metric includes tokenization, prefill, all sampling, decoding and byte delivery to an in-process consumer. Three measured rounds each generate 16 greedy tokens on each of two fixed prompts at batch one.

The software and model are warm. The SD load and one warm-up forward precede the application interval. Staging the 178,257,920 unique Q8 weight bytes into DMA memory during warm-up took a median 263.58 ms across the six primary FPGA requests. This staging can be amortized over a long-lived model instance. No board-to-host artifact transfers took place during these timed trials. The starter image was restored with exit code 0.

The loaded image, host binaries, clock evidence and raw token outputs are pinned in [clock.json](clock.json), [model/manifest.json](model/manifest.json) and [model/runs.jsonl](model/runs.jsonl). Retain the separate throughput measures when using this result in an SSD pipeline. These runs read model weights from KV260 DDR during decode. They do not measure cold NVMe reads or NAND media latency.

```sh
D=systems/ssd_npu/gemma_bulk
python3 "$D/analyze_model.py" "$D/evidence/khh1-200/model"
python3 "$D/fullhead/analyze_physical.py" "$D/evidence/khh1-200"
```
