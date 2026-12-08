# Shared absolute-time memory sensitivity

ABS-1. Run the existing frozen scalar and two-clock head RTL at 125, 166.667 and 200 MHz with the same private matrices and exact native op16/op17 output bytes. Compare R, AW, W and B handshakes, per-port addresses and completed writes. Measure from command acceptance through the first visible retirement, excluding imposed retirement backpressure. Report system and head clock edges and absolute elapsed nanoseconds, with picoseconds retained for direct clock arithmetic.

ABS-2. Each read burst becomes serviceable 192,000 ps after AR acceptance. Its first R and any held R remain in order on that port. Responses may queue behind other reads. B becomes eligible 96,000 ps after BOTH AW and final W acceptance. An eligible response is presented on the first available HP rising edge. These total handshake lower bounds do not scale with head clock.

ABS-3. Use a single decimal aggregate rate for four read and four write channels, charge every physical beat as 16 bytes, including partial-strobe writes. Rotate arbitration deterministically across eligible channels. In-order read queues and one held response per port decouple memory service from master RREADY. Count per-port backpressure, bandwidth and latency deferrals. Compare 6, 9 and 12 GB/s scenarios plus an uncapped 192/96 ns diagnostic.

ABS-4. Measure op14 using real contiguous Q8 weights and an independently scored one-hot input. Start with 4,096 rows (page-aligned shards) and measure the 262,144-row production configuration separately. Op14 scans, op16 and op17 are bounded individual requests. Hardware rates, TTFT and delivered-token throughput require other evidence.

ABS-5. Exercise fixed first-beat and B delays, round-robin progress and the shared read/write budget on an independent saturated microfixture. Check one independently broken configuration. All large-input runs are sequential, low priority, and head-only.

## Responder and measurement contract

The absolute experiment accepts aligned INCR bursts within one 4 KiB page and maintains a 12-entry in-order read request queue per HP port. AR, AW and B spend no data-channel credit. RVALID is independent of RREADY. The model charges the complete 16 bytes when it presents a new read beat and keeps that beat stable under R backpressure. A held beat is charged once. It charges 16 bytes on each W handshake even when WSTRB commits fewer bytes. Up to four already charged R beats may subsequently drain at the AXI boundary. Each measured job starts and ends drained.

Every head-clock edge earns rate × elapsed picoseconds in milli-bytes. The credit bank is capped at one edge's capacity (at least one beat) plus a fractional beat, so idle time cannot fund a long burst. A round robin scans four read lanes followed by four write lanes, can grant multiple distinct lanes at an edge, and starts the next scan after the last grant. This modeling choice omits address-dependent DRAM banks, refresh, page policy, read/write turnaround cost and PS contention. The R39 responder removes the R36 synthetic periodic READY stalls. Rate zero selects unlimited bandwidth with the same absolute latencies. At 125 MHz the per-port wire limit is 2 GB/s and four reads together top out at 8 GB/s even when the shared budget is 12 GB/s.

The elapsed interval begins on the scheduling clock's command-accept edge and ends when its retirement first becomes visible. Head and scheduling cycles count rising edges after acceptance through visibility. The separate real-scheduler check waits for the retirement handshake and therefore includes one additional 8 ns scheduling edge. Its ROM issues cache-begin and then op16, op17 and op14, with the three input vectors and three destinations in disjoint workspace ranges. The numerical path uses the existing scalar resident endpoint and the same production CDC/mux. It does not execute the full 546-command deck.

The bounded op14 model reads all 4,096 successive Q8 rows with 1,024 rows per HP shard. The full model reads all 262,144 rows with 65,536 rows per shard. Both group sizes align shard starts to pages. The same private real matrix is used in both sizes. A deterministic unit activation at component zero makes every row's score independently computable as its first FP16 scale times its first signed Q8 code. Ties choose the lowest row. The 640×1,024 op16 and full-shape L10 op17 replay native input/output tensors. The two body cases have an independently retained scalar ordered address/result witness with SHA-256 `18e625ccb3bd4eb5fd8f7fef8aae921b725e5cc188287fabe28e2f8ae194adde`.

The historical 12 GB/s baseline is a rounded rate bin. The 96-call receipt recorded 17,113,024,512 DMA bytes over 285,321,706 active fabric cycles at 199,999,998 Hz. The current libc .18 KHH2 series reported 12.22745 GB/s over 96 calls. R39 applies the rounded bin as one combined R/W cap and measures both 6 and 9 GB/s sensitivity. The KHH2 counter stream and the resident RTL system are distinct workloads. [Current KHH2 counter vintage](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/01debfd9/systems/ssd_npu/kv260_dma_evolve/results/README.md) · [Prior img03 clock attribution](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/fba002944faaaa53b96962eeb565c5e4fefb3169/designs/gemma_decoder/tb/head_clock_share/README.md)

## Replay

Supply native input directories from the frozen resident fixture package through the environment. `PROJ` and `HEAD_WEIGHTS` name the projection and LM binary arenas and `FIXTURES` names the FFN capture directory containing `cases.tsv`. Start a fresh absolute `RUN` directory. The runner checks private-input hashes and schedules one low-priority process at a time. Results need the metrics and witness hashes only.

```bash
TB=designs/gemma_decoder/dual_head/tb
mkdir "$RUN"
c++ -std=c++17 -O2 "$TB/absolute_unit.cpp" -o "$RUN/unit"
"$RUN/unit"
! "$RUN/unit" latency
! "$RUN/unit" split
python3 "$TB/absolute_sweep.py" "$RUN/data" "$PROJ" "$FIXTURES" "$HEAD_WEIGHTS" --profile bounded
python3 "$TB/absolute_sweep.py" "$RUN/data" "$PROJ" "$FIXTURES" "$HEAD_WEIGHTS" --profile full --rates 12 6
python3 "$TB/absolute_scheduled_run.py" "$RUN/scheduled" "$PROJ" "$FIXTURES" "$HEAD_WEIGHTS"
python3 "$TB/absolute_collect.py" "$RUN/data" "$RUN/scheduled" "$RUN/release"
```

Columns ending in `_backpressure` count HP positive edges with VALID high and READY low. Per-port `r_budget` and `w_budget` count otherwise eligible service candidates that the shared budget deferred. `r_latency` counts edges on which the head read request in that port's queue was too young. `b_latency` counts edges waiting for the response deadline. These counts are per port and can coincide across ports. They do not add up to execution time. The port CSV also includes accepted AR/R/AW/W/B, peak read bursts, and observed first-R and B latency minima, maxima and sums in picoseconds.

The CSV vocabulary size identifies the compiled head configuration. Its op16 and op17 entries retain their actual dimensions at every bandwidth. The captured head issues one write burst at a time. All observed B response distances in these jobs are verified against the independently timestamped AW and WLAST handshakes.

The native matrix requests issue most read and write phases in sequence. A saturated independent microfixture makes all eight read/write service candidates continuously eligible and checks the combined budget and per-channel grant counts. Its two negative controls introduce a clock-scaled latency and independent full-rate channels. Both must fail.

The frozen comparison used Verilator 5.046, Apple clang 17.0.0 and Python 3.14.6. The published timing tables link to the complete per-port measurements and command records. [Measured results](absolute_results/README.md)

The original eight-row scalar endpoint replay, including reset and injected AXI errors, reproduced the archived witness SHA-256 `2eb4a90782f39e63483f1fd8eb52481179c58c9d23253f5faa5f927a8ec7a902`. The responder unit passed all six clock/rate pairs. Its clock-scaled latency and independent-channel budget mutations each exited with status 2.
