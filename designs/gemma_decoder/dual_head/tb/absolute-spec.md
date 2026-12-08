# Shared absolute-time memory sensitivity

ABS-1. Run the existing frozen scalar and two-clock head RTL at 125, 166.667 and 200 MHz with the same private matrices and exact native op16/op17 output bytes. Compare R, AW, W and B handshakes, per-port addresses and completed writes. Measure from command acceptance through the first visible retirement, excluding imposed retirement backpressure. Report system and head clock edges and absolute elapsed picoseconds.

ABS-2. Each read burst becomes serviceable 192,000 ps after AR acceptance. Its first R and any held R remain in order on that port. Responses may queue behind other reads. B becomes eligible 96,000 ps after BOTH AW and final W acceptance. An eligible response is presented on the first available HP rising edge. These total handshake lower bounds do not scale with head clock.

ABS-3. Use a single decimal aggregate rate for four read and four write channels, charge every physical beat as 16 bytes, including partial-strobe writes. Rotate arbitration deterministically across eligible channels. In-order read queues and one held response per port decouple memory service from master RREADY. Count per-port backpressure, bandwidth and latency deferrals. Compare a 12 GB/s scenario with a 6 GB/s sensitivity and an uncapped 192/96 ns diagnostic. The historical KHH2 counter receipt measured 11.9956 GB/s over 96 calls at approximately 200 MHz. A later libc .18 KHH2 counter archive reported 12.22745 GB/s. Both are a basis for choosing the rounded scenario rate. Neither measures img03 DDR service.

ABS-4. Measure op14 using real contiguous Q8 weights and an independently scored one-hot input. Start with 4,096 rows (page-aligned shards) and measure the 262,144-row production configuration separately. Op14 scans, op16 and op17 are bounded individual requests. Hardware rates, TTFT and delivered-token throughput require other evidence.

ABS-5. Exercise fixed first-beat and B delays, round-robin progress and the shared read/write budget on an independent saturated microfixture. Check one independently broken configuration. All large-input runs are sequential, low priority, and head-only.
