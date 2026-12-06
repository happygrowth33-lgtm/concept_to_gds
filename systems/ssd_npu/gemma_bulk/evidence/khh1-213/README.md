# KV260 full-head retiming to 213⅓ MHz

The same KHH1 RTL, runtime, board, independent oracle and workload used for the 200 MHz trial ran with an updated MMCM divider. The driver reported a 99,999,999 Hz reference. The routed ratio of 32/15 gives a 213,333,331.2 Hz device clock. The starter image was restored after the test; no archive transfers ran on the board during timed queries.

| Warm application throughputs | Round 1 | Round 2 | Round 3 | Median delivered tokens/s |
| --- | ---: | ---: | ---: | ---: |
| External tuned CPU | 9.1726 | 9.2609 | 9.2507 | 9.2507 |
| Matched CPU in patched library | 9.2491 | 9.2590 | 9.2420 | 9.2491 |
| FPGA full-vocabulary projection | 11.4022 | 11.3830 | 11.3296 | 11.3830 |

The median of paired improvements over the external CPU was 22.91%, with all three rounds positive. Every query matched the independent output oracle, including the held-out prompt. The FPGA certified 96 complete projections across six measured primary requests and the native fallback count was zero. Mean inter-token latency fell from 82.21 to 61.70 ms against the external CPU (12.16 to 16.21 decode tokens/s). Mean TTFT was 481.53 ms versus 500.70 ms. Driver time per full head was 26.42 ms, equivalent to 37.85 heads/s for this operator in isolation. Device counters yield 6.751 GB/s and 6.354 GMAC/s. Median cold weight staging into DMA memory was 257.05 ms, excluded from the warm request rate.

The 200 MHz image recorded 11.1998 delivered tokens/s in a separate board session. The difference between the two medians is 1.64%. Both images passed the paired external-CPU threshold; the raw inter-image gain is below the 3% promotion threshold and the clock variants were tested in separate sessions.

```sh
D=systems/ssd_npu/gemma_bulk
python3 "$D/analyze_model.py" "$D/evidence/khh1-213/model"
python3 "$D/fullhead/analyze_physical.py" "$D/evidence/khh1-213"
```
