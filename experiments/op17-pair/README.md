# Two consecutive prompt positions on the actual fused op17 head

Two native four-port FFN heads shared the gate, up and down weight streams while producing correct results for prompt positions 0 and 1. The unchanged read multicast from `c981f965` accepted identical burst addresses and lengths from both heads and delivered each weight beat once. The experiment doubled the head compute and private state. It measures one layer-zero FFN command on this private harness.

| Two positions, command acceptance to final retirement handshake | Serial B1 × 2 | Pair B2 |
| --- | ---: | ---: |
| Nominal elapsed cycles | 147,309 | 74,329 |
| Independent AR/R and write stalls, held retirement | 149,526 | 75,501 |
| Same stalls plus extended HP2 contention | 180,183 | 90,807 |
| Read weight bytes, all three matrices | 8,355,840 | 4,177,920 |
| Activation bytes read via HP0 / down bytes written | 1,376 / 5,120 | 1,376 / 5,120 |
| Per matrix, per port, accepted 16-byte R beats | 43,520 | 21,760 |
| Shared write-port AW / W / B handshakes | 20 / 320 / 20 | 20 / 320 / 20 |

## Source binding and numerical checks

The real resident descriptor is index 30, opcode 17, input width 640, 640 final rows, and 4,178,608 logical read bytes plus 2,560 write bytes per head. The decoder accesses gate at 0x012fd000 (arena offset 3,133,440), up immediately after gate, and down at arena offset 1,740,800 via src2. The resolved descriptors in the receipt bind the original scratch addresses, first visible key and visible key count. For both configurations this private harness relocates the second position's activation and destination to disjoint scratch at 0x20003400 and 0x20011000. The deployed descriptors would normally reuse the same scratch across positions. Head RTL, exact Q8 lanes, four native readers, writer, and GEGLU bridge/ROMs are byte-identical to the resident source at `692b0fa`. The receipt pins the copied multicast source region to the op16 parent. The new wrapper sets op17 command fields and adds read-only numeric probes. The existing controller works for op17 on successful transfers.

The source A53 callback captured graph 0 on the short six-token prompt. Positions 0 and 1 are token IDs 2 and 818. Each normal or stalled run checked the following.

| Per run across both positions | Evidence |
| --- | --- |
| 4,096 gate FP32 and 4,096 up FP32 | Each of four shards' global row IDs, row count and binary32 values checked against native callback steps 36 and 37. |
| 4,096 pre-quantization GEGLU products | Every bridge STORE value compared in native round-robin shard order to a separate scalar model driven by captured gate/up and the independently dumped A53 GELU lookup table. These are model-derived FP32 references. |
| 128 hidden Q8 blocks, 4,352 bytes | All 64 ordered blocks per position, including scales and codes, compared directly with the native input to projection step 39. |
| 1,280 final down FP32 | All 640 rows per position checked at the compute trace and again in external writeback memory against the direct A53 output of step 39. No missing or duplicate row or block accepted. |

Corrupting the last byte of position 1’s hidden oracle and independently corrupting its final output oracle caused the paired test to fail the intended comparison. The two complete heads have separate activation cache, gate/up staging, GEGLU/quantization and output buffering. The four weight ports and one write port are shared. This experiment did not measure area or routed timing.

## Visibility, contention and limits

One 128-bit beat can advance per port per clock. Each port maintains up to eight in-order reads of up to 16 beats with 4 KiB splits. First R is eligible 24 clocks after AR. A write burst becomes visible to the test memory once AW and the final W have both been accepted, and B becomes eligible 12 clocks later. Writes are staged per burst and preserve full byte strobes, row order and WLAST. Head 1 acquires the write port once head 0 asserts retirement. Separate result buffers keep early writes private to their owning positions. A public decoder scheduler, atomic group commit and cache coherence are outside this harness.

In the nominal run, issue was clock 1 in both configurations. The serial baseline made position 0's first burst visible at 73,092 and its final burst visible at 73,641. Its first retirement occurred at 73,655. In paired mode position 0's first/final visibility was 73,159/73,708 and its final B was 73,720. Head 0 asserted retirement at 73,722. Position 1's first/final visibility was 73,767/74,316, its final B was 74,328 and joint retirement was 74,330. The paired run accelerates completion of both outputs. Position 0's first output does not become visible earlier.

The stalled runs vary AR and R eligibility independently per port, hold AWREADY low except once every 19 clocks, stall W independently, and withhold retirement acceptance for 23 clocks. Mode 2 also withholds new AR/R opportunities on HP2 for the first 103 clocks of each 509-clock period. An already asserted RVALID remains asserted until accepted. The test checks held AR addresses and lengths, correct phase/shard boundaries and payload counts, per-position fault/index/epoch/position and complete B drainage before retirement. Both modes leave every output unchanged. The synthetic contention schedule has no external request generator.

The measured cycles include activation fetches, both projections, overlapping GEGLU, hidden activation loading, down projection, output writes, B responses and retirement. The tested memory returns OKAY. Bus faults, unilateral resets, competing public command owners, the wider decoder, other layers and board execution are outside this result.

## Reproduce

Use one compiler worker and one Verilator thread. The private inputs are the original A53 projection callback stream (beside its graph and prompt receipts), packed projection arena, raw A53 GELU table, and resolved decoder TSV, in addition to the generated simulator. Choose a fresh absolute build and result directory. The release contains only the test sources, hash bindings and compact counters.

```sh
bash build.sh /absolute/fresh-sim
python3 measure.py /absolute/fresh-sim /path/short.proj.bin /path/projections.bin /path/target.bin /path/expected.tsv /absolute/fresh-results
python3 verify.py /absolute/fresh-results
```

For an offline check of the released receipt, run `shasum -a 256 -c SHA256SUMS` and `python3 verify.py` in this directory.


## Epoch provenance correction for the frozen measurement

At the measured commit `9fa0f04e1130053044b2fbd882ce179667afe32c`, both commands used descriptor index 30 and positions 0 and 1. The private wrapper explicitly set `cmd_epoch = position + h + 1`, producing synthetic epochs 1 and 2 for both the serial and paired tests. The isolated head returned those tags. In the public decoder, `cmd_epoch` equals the session's `begin_epoch` for every position, and token admission requires the same epoch. The last two fields of the frozen resolved TSV are `first_key` and `visible_keys`. The reported arithmetic, transfer and timing results are from the isolated synthetic-tag configuration. The SHA256SUMS file belongs to that frozen evidence snapshot and its README hash refers to the original wording.
