# KHC1 physical transport and projection

RTL revision `ff5e22bc62e9ae0bca3070e709394c7a2f2db090` runs on the KV260. The SHA-256 in [clock.json](clock.json) identifies the loaded bitstream. Host revision `985567c6350c6ffb575ae92d9aef7d5374930329` includes the target-built driver. The processor ran at 1.333 GHz. The driver reported the enabled PL0 reference as 99,999,999 Hz. The routed PLL doubles it. Device rates derived from counters use this 199,999,998 Hz clock. Absolute wall rates use Linux monotonic time.

The physical HP smoke test accepted two bounded commands of 8 KiB each with independently checked data. In the signed Q8 fixture, six independently checked row commands produced 480 exact signed 32-bit partials. The negative test exercised invalid submissions before the first positive transfer.

The bulk trial filled and checked 178,257,920 unique bytes in a low-DDR Linux DMA allocation. Each timed round read the entire region once on HP0 and once across both ports. Dual port splits the region into two contiguous halves, with distinct expected and observed checksums per port. After one untimed round, the three-round aggregate verified host-wall throughput was 3.1971 GB/s on HP0 and 6.3837 GB/s across HP0 and HP1. Median paired speedup was 1.9973×. These figures describe sequential DDR reads with a checksum, including command issue and result verification. The SD card, NAND flash, and an NVMe controller are outside this timing interval.

Run from the repository root to recompute the transfer metrics and validate hardware counter bounds.

```sh
D=systems/ssd_npu/gemma_bulk
python3 "$D/check_bw.py" "$D/evidence/khc1/bandwidth.jsonl" \
  --verified-fabric-hz 199999998 --clock-evidence "$D/evidence/khc1/clock.json"
```

During the first round, two board-to-host copies archived 8.2 MB each of executable artifacts. File timestamps put the transfers at approximately 12:41:24–29 UTC, within the lifetime of the first short-prompt PL process. The runner reports total process completion and the application interval duration separately. The exact overlap with the application timer is unknown. All rounds are retained. The full-head candidate has a separate campaign.

## Full-model replay on KHC1

The board ran one native-shadow qualification and all 21 timed queries across three arms. The independent oracle matched every output token ID and delivered byte, including the held-out prompt. The physical head projection offloaded its first row of 640 Q8 weights; the native ARM runtime evaluated the other 262,143 rows and applied the scales to the recovered four partials per block. Timed PL work aggregated across the six primary requests was 96 submitted rows, 1,920 blocks, 122,880 bytes and 12,746 device cycles. Separate warm-up counters are excluded.

| Arm | Round 1 | Round 2 | Round 3 | Median delivered tokens/s |
| --- | ---: | ---: | ---: | ---: |
| External tuned CPU | 9.2242 | 9.2104 | 9.2573 | 9.2242 |
| Patched runtime, CPU control | 9.0507 | 9.1782 | 9.2104 | 9.1782 |
| Patched runtime, one FPGA row | 8.2542 | 9.1603 | 9.2057 | 9.1603 |

Median paired changes were −0.56% versus the external CPU and −0.20% versus the matched CPU control. All three external-CPU pairs were slower. The candidate missed the declared promotion threshold. The loader confirmed quiescence after the test and restored the starter image with exit code 0. This physical test supports a transfer of one exact projection row end to end; the wider head has its own image and experiment.

The application clock starts immediately before tokenizing the prompt and ends after appending the final decoded text bytes to the in-process consumer. At batch one, each process runs one prompt and 16 greedy generated tokens. The statistic combines two prompt timings per round, weighted by their 32 total tokens. SD loading, process setup and the one-token warm-up precede the interval. CPU staging and FPGA requests made during the application interval count toward latency.

```sh
python3 systems/ssd_npu/gemma_bulk/analyze_model.py systems/ssd_npu/gemma_bulk/evidence/khc1/model
```
