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
