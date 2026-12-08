# Four-port op16 with four tagged arithmetic pipelines

The private descriptor holds two activation addresses, a common matrix base, and two destinations. It accepts the fixed 640-by-2048 layer-0 FFN gate. Read address/response, write address/data/response, expected A53 words, starts and retirement follow the sibling op16-pair bench. The production decoder cannot issue the private descriptor.

| Accepted command through retirement | Two sequential native B1 | Private 8-lane B2 | Private 4-lane tagged B2 |
|---|---:|---:|---:|
| 24-clock first R, 12-clock B | 53,275 | 28,654 | 31,735 |
| Same latencies plus fixed stalls | 53,649 | 29,023 | 32,103 |
| Physical matrix bytes | 2,785,280 | 1,392,640 | 1,392,640 |
| Activation / output bytes | 1,376 / 16,384 | 1,376 / 16,384 | 1,376 / 16,384 |

The control and eight-lane figures are from the independent runs at c981f965. All three read at most eight bursts per physical port and write 64 bursts on one physical path. Each run compares all 4,096 FP32 words to the board capture for positions 0 and 1. The 24/12 clocks model the fabric response timing.

## Initiation interval and output order

The native dot groups products at offsets 0,1,8,9 in each half, combines the two integer halves, multiplies by the recoded block scale and accumulates four FP32 terms by alternating Q8 block parity. The tagged dot places position zero and one consecutively through this pipeline for each shared 34-byte weight block. A four-bit pipeline carries the position of accepted arithmetic to the right accumulator bank. Each position follows its own original parity and rounding sequence. Once the last two contributions drain, one four-adder bank reduces both positions in turn. The per-position storage increase is eight recoded 33-bit accumulators per spatial lane plus a second activation bank holding 20 272-bit blocks. Both output positions have a full native result store.

With uninterrupted input, the native K640 row takes 20 acceptances, four drain clocks, three reduction clocks and one output handshake. The paired arithmetic accepts 40 slots, drains four, then reduces/outputs twice. This yields a 52-clock ideal interval. A contiguous 680-byte weight row occupies 42.5 128-bit beats on average, with alternating row alignment. The existing 64-byte unaligned gearbox retains the same block across two arithmetic acceptances. Its weight-byte stream carries alignment across all 512 rows. The only padding discarded is the eight bytes after each activation. Measured steady-state row-pair intervals are 54 clocks. The verified per-row wait histogram counts clocks with the arithmetic ready for a slot but no complete weight block available.

## Area boundary

| Standalone arithmetic unit (same XCUP Yosys options) | LUT1–6 | FF | DSP48E2 |
|---|---:|---:|---:|
| Native one-position dot | 6,286 | 1,484 | 42 |
| Tagged two-position dot | 7,044 | 1,754 | 42 |

A four-lane tagged unit uses four instances of the second arithmetic pipeline. The private dual-head design uses eight instances of the first. The matched maps cover the isolated arithmetic. Activation RAMs, output buffers, readers, write logic, controller, shell and routed frequency require their own integrated measurements. These private command-cycle results have a single FFN gate workload and cannot give a prompt throughput or image-fit claim.

## Reproduction

Use the experiment worktree as the current directory, an existing absolute parent directory for fresh outputs, and the same frozen evidence directory D as the sibling experiment. The extraction script verifies the complete A53 capture hash, gate matrix slice and original RTL. The second command reruns both AXI profiles and rejects a one-bit mutation of the last A53 word.

```sh
experiments/op16-contexts/build.sh "$OUT/build"
python3 experiments/op16-contexts/measure.py "$OUT/build" "$D/board/public-ffn-native/short.proj.bin" "$D/full-runtime-data/segments/projections.bin" "$OUT/verified"
python3 experiments/op16-contexts/area.py "$OUT/area"
```
