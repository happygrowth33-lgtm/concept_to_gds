# A four-lane fused FFN for two prefill positions

The private four-lane descriptor completed layer 0 for positions 0 and 1 of the captured six-token prompt. In each case the gate and up projection cover 2,048 rows at K=640, and the down projection covers 640 rows at K=2,048. The measurements start at first descriptor acceptance and end at final retirement handshake.

| Simulated fabric profile | Two native serial commands | Private eight-lane multicast | Private four-lane tagged |
|---|---:|---:|---:|
| 24-clock first R, 12-clock B | 147,309 | 74,329 | 81,440 |
| Fixed channel stalls, 23-clock retirement hold | 149,526 | 75,501 | 81,654 |
| Same stalls plus HP2 blocked 103 of 509 clocks | 180,183 | 90,807 | 90,870 |

The tagged implementation uses four physical HP readers and four tagged dot pipelines for both positions. The gate, up and down passes each read 21,760 matrix beats per port. Both paired alternatives read 4,177,920 matrix bytes and the serial control reads 8,355,840. Every alternative reads 1,376 activation bytes and writes 5,120 output bytes over one physical write port, with 320 W beats and 20 B responses. The tagged run completes 7,111 clocks later than the eight-lane run under the fixed service profile. The difference falls to 63 clocks under the asymmetric HP2 profile.

## Numerical and completion boundaries

The immutable control at 9fa0f04 supplies the same C++ AXI responder, source captures, row scoreboard, compact ROMs and masked RVALID behavior. In all three runs the tagged candidate matched 4,096 gate FP32 words, 4,096 up FP32 words, 128 quantized Q8 blocks and all 1,280 down words at both the arithmetic and external-write boundaries. The intermediate 4,096 FP32 GEGLU products matched a scalar reference derived from the captured A53 gate/up and separate A53 GELU table. The quantized down-input and FP32 projection outputs come directly from the board's projection capture. Flipping one bit in the last position-1 hidden block or in the last external word triggered its corresponding independent check.

| Nominal event clock | Position 0 | Position 1 |
|---|---:|---:|
| Last gate row | 27,822 | 27,826 |
| Last up row | 55,503 | 55,507 |
| First / last quantized activation block installed | 56,599 / 56,662 | 56,599 / 56,662 |
| First / last down row | 56,838 / 80,211 | 56,842 / 80,215 |
| Last visible result burst | 80,815 | 81,427 |
| Last B response / position completion | 80,827 / 80,829 | 81,439 / 81,441 |

Position identity, command index and epoch are checked at each completion. The first result's B response precedes the second writer's first visible burst. Each position's complete result is visible before its own B and completion. The combined ticket waits for both positions. The control bench supplies distinct activation/result scratch addresses for the second position. The production decoder issues serial commands using recycled scratch and cannot issue this private descriptor. Capacity here is exactly two concurrent positions.

## Arithmetic and storage

A tagged lane holds each 34-byte weight block until both positions have accepted it, alternates their activation banks and carries the position through the frozen integer/recoded floating-point stages. Each position has its own parity accumulators; a common adder bank reduces the two positions in sequence. Gate/up consume 20 shared blocks per row, down consumes 64. The two original GEGLU/Q8 bridges overlap their work with up, collect results in private gate/up buffers, and install both completed hidden vectors before down starts. HP readers can advance independently across each contiguous 348,160-byte shard.

| Declared storage in the four-lane subsystem | Bytes | Basis |
|---|---:|---|
| Gate and up scores across both positions | 32,768 | Two projections × 2,048 FP32 × two bridges |
| Staged quantized hidden vectors | 4,352 | 64 × 34 bytes × two bridges |
| Active/hidden activation banks across the four lanes | 17,408 | Two 64-block banks per lane; original 20-block input later replaced by down input |
| Output writer RAM | 16,384 | Two native 8 KiB stores, of which 5,120 bytes hold down outputs |
| Native reader data FIFOs | 8,192 | Four 128-beat FIFOs × 16 bytes |

These counts are RTL array capacity before synthesis and omit smaller pipeline, queue, bridge and partial-output registers. Earlier source-matched standalone arithmetic maps measured 7,044 LUT1–6, 1,754 FF and 42 DSP48E2 per tagged dot versus 6,286, 1,484 and 42 per native single-context dot. The tagged subsystem instantiates four dots and two GEGLU bridges. The multicast subsystem instantiates eight native dots and two bridges. Integrated synthesis, routing, frequency, device fit, decoder scheduling and full-model performance remain unmeasured for these private candidates.

## Reproduction

Use a fresh absolute output parent and the local corrected evidence directory D. The build and simulations use one worker. The tracked verifier can check both frozen receipts without loading the model.

```sh
python3 experiments/op17-contexts/verify.py
experiments/op17-contexts/build.sh "$OUT/build"
nice -n 15 python3 experiments/op17-contexts/measure.py "$OUT/build" "$D/board/public-ffn-native/short.proj.bin" "$D/full-runtime-data/segments/projections.bin" "$D/board/gelu/target.bin" "$OUT/verified"
```
