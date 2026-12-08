# R19 HP0 read-line experiment

The control is the four-lane M4 decoder at `29b79f25c8cfccabf56875ad9622e35e278cac34`. The RTL candidate at `692b0fa99a6774530a119c5d3be207e87f4090b2` adds a descriptor-scoped buffer to the shared local tensor transport on HP0. A miss can request a 16-beat, 256-byte aligned line, and a hit returns one requested beat. A matching write invalidates the cached line. Descriptor completion, loss of ownership and reset invalidate both entries. Arena restrictions, alignment, error handling and the single-owner DMA assumption are specified in the [frozen contract](candidate/spec.md).

## Matched results

All four full-system Verilator runs exited 0 with empty stderr. Each retired 3,801 commands over seven positions, returned token IDs 9079 and 236761, and delivered the same seven bytes (` Paris.`). All 126 FFN capture pairs matched frozen M4 byte for byte. All 121 pairs available from the independent A53 capture matched. The early layer-17 cuts at prompt positions 0–4 were unavailable. The nominal uncached M4 control reproduced the full R18 CSV byte for byte. [Matrix](matrix.json) · [Uncached nominal receipt](matrix/m4-1-1/score.json) · [Two-line delayed receipt](matrix/readline-24-12/score.json)

| First R / B edges | RTL | Whole request clocks | Six prompt calls, clocks | One feedback call, clocks | Local decode retirement clocks |
| --- | --- | ---: | ---: | ---: | ---: |
| 1/1 | M4 | 29,590,016 | 23,074,850 | 6,514,094 | 1,466,820 |
| 1/1 | Two-line | 29,081,120 | 22,638,800 | 6,441,248 | 1,393,915 |
| 24/12 | M4 | 46,429,754 | 37,435,772 | 8,992,910 | 3,932,106 |
| 24/12 | Two-line | 33,280,538 | 26,236,982 | 7,042,484 | 1,982,057 |

The two-line transport reduced whole-request clocks by 1.72% at 1/1 and 28.32% at 24/12. The single feedback call fell by 1.12% and 21.69% respectively. The whole request includes 1,072 startup clocks. The two call columns sum its seven reconstructed MMIO calls. [Matched retirement costs at 1/1](matrix/comparison-1-1.json) · [Matched retirement costs at 24/12](matrix/comparison-24-12.json)

Summing 23 extra response edges for every AR and 11 for every B overstates elapsed command time for attention opcode 11. Across the local feedback descriptors the delayed-minus-nominal totals are 2,465,286 observed versus 2,496,498 additive clocks for M4 and 588,142 observed versus 598,078 additive clocks for two-line. Per-op comparisons put the entire gap in opcode 11 for this run. The full request uses the observed end clock. [Sensitivity calculation by position](matrix.json)

## Workload and memory model

The matrix varies the transport and the response latency independently. All four cases use the same fixed six-token prompt, one feedback position, 546-word ROM, four-port striped FFN, workload fixture and A53 captures as the nominal M4 comparison. Each RTL uses one simulator executable for both latency settings. Numerical parameters in caller and responder are integers in fabric clock cycles.

| Response profile | Earliest first R after accepted AR | Earliest B after both accepted AW and WLAST | Other behavior |
| --- | ---: | ---: | --- |
| Nominal | 1 | 1 | No extra READY gating |
| Delayed | 24 | 12 | No extra READY gating |

The 24/12 distances correspond to 192/96 ns **if** the fabric runs at 125 MHz. These are synthetic sensitivity settings. The historical KHH2 head service measured 11.9956 GB/s across four HP ports at 200 MHz over 96 high-concurrency head calls. Its physical short-prompt decoder delivered 16.328 post-first-token tokens/s with a CPU body. Low-depth HP0 response latency for this workload remains unmeasured. [KHH2 measurement boundaries](../resident-ffn4-rope-m4/README.md#throughput-measurement-boundaries) · [Physical byte and clock denominators](../resident-ffn4-rope-m4/roofline/audit.json)

The responder allows up to 64 read and 64 unmatched write-address entries per port and up to 512 unmatched write beats. The four independent ports share no DRAM capacity model. Bank conflicts, refresh and inter-port arbitration are outside the simulation. Responses may wait behind earlier bursts, and later beats may transfer on consecutive clocks. The responder was tested for backpressure on all five channels, early W, address containment, poison and cadence. [Responder contract and queue limits](stimulus/address-model/ddr-latency.md) · [Directed test](stimulus/response-checks/ddr_port_test.cpp) · [Recorded result](validation/port-test.txt)

Across six archived short physical read commands at 200 MHz, command clocks minus beats per port ranged from 47 to 106 cycles. Sixteen-beat bursts and up to eight outstanding reads hid response latency. None of those runs timed writes. [Physical samples](diagnostics/latency-evidence.json) · [KHH2 raw command records](../../roofline/four-port/hp-smoke.jsonl)

The locally accepted byte demand is the software-visible request. Physical read and write bytes come from successful AXI handshakes. The request timer is the simulated host interval, including its polling cadence. Position 6 is the single post-first-token call. The first five positions have no gather and position 5 publishes the first output. Summed instruction-retirement clocks exclude controller transitions and host polling. Both boundaries are retained. The matrix measures RTL simulation, with no physical executable image or measured application token rate.

The four private scores, two per-policy comparisons and two demand-only predictions regenerated byte for byte. Both timing profiles produced the same address prediction report. [Integrated experiment report](stimulus/address-model/measured-ddr-latency.md) · [Uncached control across responder settings](matrix/m4-latency-comparison.json)

## Decode traffic

Decode position 6 retired 454 local descriptors. They requested 1,411,760 read bytes and wrote 679,408 bytes. Uncached M4 used 88,235 single-beat read requests. The two-line transport used 5,695 16-beat fills and served 82,540 hits. Both had 42,463 writes. Two independent address models checked the ordered sequence of 131,152 demands, writes and retirements and the actual 48,158 candidate AR/AW addresses and lengths. The full decoder retained its large, separate four-port streams. The head read 178,258,608 bytes and the 18 FFN commands read 75,214,944 bytes in this decode position. [Command and port accounting](matrix/m4-1-1/score.json) · [Address oracle](matrix/address-predictions-1-1.json)

The implemented transport fetched 1,457,920 bytes. Its 2,885 unused beats cost 46,160 bytes, or 3.27% of logical demand. It averaged 15.49 demand beats per accepted AR. Flushing both tags on every write would require 8,553 fills, while advancing replacement on each read hit (LRU) would require 5,515. All 180 extra round-robin fills over the LRU model occurred in opcode 8. The two alternative policies were evaluated by replaying the demand trace in software. [Policy and opcode comparison](matrix/comparison-1-1.json)

## Verification

The package preserves the frozen simulator source, the scoring source and directed test sources. The runtime fixture, native data and compiled binaries are bound by SHA-256. The two original manifests use symbolic `CAMPAIGN/` paths here. Their original byte hashes are included. Private checkouts were also removed from the log excerpts for the transport and mutation tests. [Source lineage](lineage.json) · [Control manifest](stimulus/baseline-manifest.json) · [Candidate manifest](stimulus/candidate-manifest.json)

The transport bench covered 332 seeded reads with 55 hits, 276 misses, 272 line bursts and four single-beat misses. The scheduler test exercised 11,024 address-containment probes across all 16 aligned base offsets. The control bench observed capability and epoch checks, protected writes, DDR fault drain, rejection and restart. Seven individually injected mutations failed at their expected checks, covering loss of ownership, aliasing, speculative errors, publishing a bad fill, early RLAST and the two range edges. [Mutation receipt](validation/mutation-receipt.json) · [Range test](validation/ranges.log) · [Control test](validation/control.log)

Bounded formal verification passed through 32 steps with unrestricted channel stalls. A separate 52-step proof checked one watched memory bit with four competing lines and a ready memory. The cover trace reached a fill followed by a hit at step 22. [Proof scopes and digests](validation/formal.json)

The frozen resource hypothesis was fewer than 500 added LUTs. The Yosys comparison uses the implemented scheduler, mux and transport with four endpoint actors represented as black boxes. FPGA clock closure, placement, routing and power remain outside that measurement. The raw cell dictionaries are included for each arm. [Original M4](resource/original/summary.json) · [Buffer disabled](resource/off/summary.json) · [Buffer enabled](resource/on/summary.json)

| Matched subassembly map | LUT1–6 | FF | RAMB18 | RAMB36 | RAM32M16 | DSP |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original M4 | 2,037 | 905 | 7 | 0 | 0 | 0 |
| Buffer disabled | 2,033 | 905 | 7 | 0 | 0 | 0 |
| Read-line RTL in the four-case experiment | 2,775 | 970 | 7 | 2 | 0 | 0 |
| Smaller area child | 2,383 | 969 | 7 | 0 | 10 | 0 |

The integrated candidate added 738 raw LUTs, 65 FFs and two RAMB36 over the uncached M4. The separate child at `08ab61b37b9196ad4f780693acbd6e888c721659` implements the same semantics with distributed RAM and an equivalent range check. Its increments are 346 raw LUTs and 64 FFs. Charging eight LUT sites per RAM32M16 gives 426 incremental sites, within the original 500-site target. Its combinational bounds proof covered arbitrary 32-bit addresses and bases and 64-bit ends. Transport equivalence proved 4,545 enabled and 448 disabled points. The differential test matched all 9,925 checked edges, supporting zero added protocol cycles. Twelve injected faults were rejected. Full-system replay, full-top mapping, placement and hardware timing for the area child remain open at this checkpoint. [Area receipts](diagnostics/area-child/area-result.json) · [Child qualification](diagnostics/area-child/qualification.json)

## RTL decision

The two-latency matrix supports taking area child `08ab61b` into **full-system verification and full-top mapping**. Its parent reduced feedback time under both modeled latencies, and the child's subassembly equivalence and area results justify that next test. The active physical candidate remains the R18 M4 image stage. R19 produced zero physical images and supplies no device frequency, power, routed timing or measured application throughput. [Current physical source and release boundary](../resident-ffn4-rope-m4/README.md#release-and-physical-queue)

## Reproduction

Run these commands from this directory with Python 3.11 or newer.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B matrix.py --check
python3 -B recheck_traffic.py
```

Each case's `score.json` records the SHA-256 of its original `axi.csv`, `logical.csv` and `decode-local.csv`. The `traces` directory stores the numeric simulator CSVs as deterministic gzip streams with zero timestamp and empty filename. Files with identical original bytes share one member. The decode trace contains synthetic addresses within the published simulated arena ranges, event types and beat counts. To retain all restored source CSVs, pass `--extract NEW_DIRECTORY` to `recheck_traffic.py`. It verifies each uncompressed digest, all four per-command HP records, every logical descriptor and both independent decode-address models. The matrix checker reads the frozen public request and earlier M4 receipt from the same Git tree. It cross-checks the command and port records, tokenizer outputs, retired times and reconstructed MMIO intervals. The original full scorers additionally require the private captures, model arena and instrumented executable. The simulation-side checker compares demanded and returned data, including line hits and speculative fill boundaries.

The measured harness comes from `56f89930e21d8774bc631e42aaf0ee0d990fefc2`. Its two design binaries used the same instrumented source. The responder regressions are pinned at `c3f0892`, the native/handshake scorer at `77ec794`, the demand-only predictor at `398a983`, the RTL test suite at `6ff4c4c` and the policy comparison at `df023bc`. [Per-file hashes](lineage.json)

Run `python3 -B recheck_transport.py` with Icarus Verilog and Python to rebuild the transport and range tests and match every mutation's failure against its archived witness. The included 546-word ROM contains the dispatch descriptors used by the range test.

Add `--formal` to `recheck_transport.py` to run the 32-step control check, 52-step watched-bit check and fill-to-hit cover with SymbiYosys, Yosys/ABC and Z3. From `validation/disabled-equiv`, run `yosys -s equivalence.ys` to recheck all 376 default-disabled transport equivalence points.

The two separately authorized Claude CLI reviews reported valuations of $3.0957574 in 389.849 seconds for the R15 roofline and $4.5376882 in 476.617 seconds for R19 latency qualification. Full campaign cost is unknown. [Per-call usage counters](diagnostics/review-usage.json)
