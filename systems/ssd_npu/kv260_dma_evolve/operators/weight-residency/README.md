# BODY4 weight residency and polling

The pinned Gemma Q8_0 GGUF contains 106,536,960 bytes of body projection weights across 18 layers and 126 tensors. The legacy path copies this payload from userspace for every B1 body forward. The resident path loads it once per open epoch. Both feed the same weight payload from DDR to the PL for each B1 forward.

| Traffic or storage | One B1 forward | Fifteen positions after first output |
|---|---:|---:|
| Legacy userspace weight copy | 106,536,960 B | 1,598,054,400 B |
| Resident userspace weight copy after seal | 0 B | 0 B |
| Userspace activation copy, either path | 119,952 B | 1,799,280 B |
| PL activation reads, four workers with beat padding | 482,688 B | 7,240,320 B |
| PL weight reads, either path | 106,536,960 B | 1,598,054,400 B |
| PL result writes and subsequent host reads, each | 995,328 B | 14,929,920 B |

The HYBRID process submits 126 B1 warmup jobs, then three final-layer prefill FFN jobs, then 15 × 126 after-first jobs. The three prefill jobs contribute 4,177,920 weight bytes. Expected legacy command copies total **1,708,769,280 bytes for the process**. The corresponding resident totals are **106,536,960 bytes during setup and zero during commands**. Fifth-engine work, the head, KV cache and CPU graph operations lie outside these counters.

## Physical layout

[shards.csv](evidence/shards.csv) gives each of the four workers' source and destination offset, row span, SHA-256 and exact payload for every slot. The logical per-worker concatenation is 26,634,240 bytes. The driver allocates a separate coherent extent for each worker and layer. Each of 72 extents holds 1,479,680 useful bytes, rounded to 1,482,752 bytes on 4 KiB pages. Active resident extents total **106,758,144 bytes** including 221,184 bytes of page rounding. The per-slice destination is the extent base plus `extent_offset`. The `arena_offset` column describes the logical concatenation. The original GGUF uses absolute byte offsets. [Catalog cross-check](evidence/catalog-check.json) · [Geometry and per-role traffic](evidence/geometry.json)

The independent board operator's reserved-heap preflight held 13 allocations totaling 367,415,296 bytes, including four page-rounded 26,636,288-byte body allocations plus head, fifth-engine, activation, result and legacy scratch space. The subsequent 81-region allocation test held, touched and checked the matching 72-extent plan at 367,628,288 bytes. In that allocator-only run, 15 source-to-reserved-heap userspace copies took 737.006 ms total, 2.168 GB/s, with 49.072 ms median per traversal. These measurements cover userspace memcpy. Kernel copy speed, accepted device addresses and application latency require device observations. Board artifacts are `board/resident/{physical.log,estimate.json,cma72-receipt.txt,final-board.log}` under the campaign build.

## Polling and grouping

Four 128-bit HP streams at 125 MHz have an 8.0 GB/s combined interface ceiling. Balanced B1 payloads place a 13.377456 ms lower bound on body PL reads. Charging writes against the same aggregate capacity raises that to 13.501872 ms. The model assumes the arithmetic keeps up, reads align as measured in the contract, and no other device contends for DDR.

| Hypothesis, 80% read utilization | Launches | Modeled command time per B1 | Modeled spin occupancy |
|---|---:|---:|---:|
| Existing immediate poll, then 25 µs wake cadence | 126 | 18.450 ms | 0 extra core-ms |
| Immediate poll, spin up to 250 µs, then same cadence | 126 | 16.722 ms | 16.722 core-ms |
| Group Q/K/V and gate/up, same sleep cadence | 72 | 17.550 ms | 0 extra core-ms |
| Grouped with bounded spin | 72 | 16.957 ms | 13.357 core-ms |

Weight residency removes the largest identified host copy. Among the two secondary hypotheses at the stated cadence, bounded spinning gives the larger modeled command-time reduction, 1.728 ms versus 0.900 ms for grouping alone. At 80% utilization and fixed 10 or 40 µs wake cadences the separate-job spin benefit ranges from 0.198 to 1.998 ms. General spin occupancy can reach 31.5 core-ms per separate B1. Linux requests `usleep_range(10,40)` after an unsuccessful immediate poll. OS wakeups and register-poll overhead require measurement. In particular, the 250 µs limit is a busy-wait budget.

Grouping saves only 148,608 PL activation bytes, 18.576 µs at the full interface ceiling. It also eliminates 54 fixed launch costs. Grouping overtakes spin alone at the central modeled settings if each avoided launch has over 15.337 µs of additional fixed delay outside the modeled polling window. Combined outputs require reordering per-worker slices and a compatible weight packing or gather descriptor. The current sealed lexical catalog places other tensors between Q, K and V. The linked scenario grid covers both schedules and multiple efficiencies, sleep cadences and spin thresholds. The model contains no application tokens/s estimate. [Scenario grid](evidence/geometry.json)

## Validation and reproduction

From this directory, using the campaign build layout:

```sh
model=../../../../kv260-gemma-board/build/local/model.gguf
driver=../../../board/body4-resident-src
python3 geometry.py "$model" evidence > /dev/null
python3 check_catalog.py "$driver/catalog.inc" evidence/shards.csv
python3 run_probe.py "$driver" "$model"
provider=../../../full-runtime/experiments/kv260-full-runtime/body4/residency/evidence/v2
python3 test_receipts.py "$provider/resident-probed.log"
python3 check_receipts.py "$provider/per_call-probed.log" --mode per_call --forwards 2 --spin-us 0
python3 check_receipts.py "$provider/resident-probed.log" --mode resident --forwards 2 --spin-us 0
```

The host probe uses the actual kernel command, stage, resident, copy-meter and ioctl source with CPU memory and register doubles. It maps the GGUF twice, rejects unreadable-range accesses at the copy boundary, and sets the exact user mapping passed to LOAD to `PROT_NONE` after SEAL. The separate read-only map serves as the testing oracle. It checks every staged row span on every emulated START and verifies all signed Q40 outputs on repeated and changed one-hot activation vectors. Its two legacy traversals copied 213,073,920 weight bytes. All 378 resident commands, including a reverse slot traversal, completed with zero weight bytes copied. Attempts to substitute a different equal-shaped tensor, use an unsealed or stale epoch, duplicate a LOAD, reseal, send a user weight pointer or exceed the spin budget failed as expected. A new epoch requires fresh weights. Host checks exercise the driver's release state machine and mock coherent extents and MMIO. The kernel module's binding, close teardown under real I/O and DMA transport require physical tests. [Probe counters and source digests](evidence/probe.json)

For a full HYBRID run, point the command below at one process's stderr. Use `--mode per_call` for the control and set `--spin-us` to the recorded configuration. The checker validates exact slot sets for warmup, final-layer prefill and each subsequent complete B1, ordinal and epoch continuity, 8,076 child row spans/counters, both cumulative copy-meter snapshots, geometry and every optional per-command sample. Each 126-slot group accepts any operation order. The provider validates the three distinct hardware masks before logging their common value. Raw graph logs own token and phase identity. When timing uses only process-level GET_COPY_TOTAL snapshots, nonnegative cumulative deltas permit a strict zero-copy test across the entire resident run. The per-command geometry fields serve as expectations in both arms. Fifteen negative fixtures cover missing commands and child rows, stale epochs, equal-shape tensor confusion, hidden weight bytes and incomplete meter streams. [Mutation results](evidence/negative.json)

```sh
python3 check_receipts.py /path/to/one-process.log --hybrid --mode resident --spin-us 0
```

The four `evidence/provider-v2-*.json` summaries use the native provider's two-forward device-double fixtures from full-runtime commit `55607c67c2b3ae8a96bef8bd531842ecf75bd340`. Their meter source field describes the ioctl protocol exercised by the double. Their elapsed times do not measure a KV260. Older real-GGML v1 host logs pass with explicit `--v1-geometry-only` and report a missing cumulative meter.

The independent checker also accepted all four complete v2 real-GGML host graph logs from `full-runtime-data/body4-resident-graph-v2/{short,storage}-{per_call,resident}.log`. Each had the expected 2,019 commands, 8,076 child receipts and complete process-level copy meter. SHA-256 identifies each raw input. [Four whole-graph receipt summaries](evidence/graph-v2.json)
