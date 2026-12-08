# Paired fused op17 on two prompt positions

Two copies of the resident four-port FFN head complete a layer-0 fused op17 for prompt positions 0 and 1 in **74,329 cycles**, versus **147,309** for two consecutive commands on one head. The paired configuration reads each gate, up and down weight stream once. Both configurations reproduce the native results through all 640 down-projection outputs per position. The initial position's first visible output arrives **67 clocks later** in the paired run. [Raw run logs](raw) · [Numeric and source receipt](receipt.json)

| Fixed 24/12 simulation, first command accepted to final retirement accepted | Serial, one head | Paired, two heads |
| --- | ---: | ---: |
| Nominal cycles | 147,309 | 74,329 |
| Per-port AR/R and write stalls, retirement held for 23 clocks | 149,526 | 75,501 |
| Same stalls plus HP2 blocked for 103 of every 509 clocks | 180,183 | 90,807 |
| Total weight bytes read across three matrices | 8,355,840 | 4,177,920 |
| Activation bytes read / final bytes written | 1,376 / 5,120 | 1,376 / 5,120 |
| Write address / 16-byte data / response handshakes | 20 / 320 / 20 | 20 / 320 / 20 |

The test uses released resident descriptor 30, opcode 17, on the first two positions of the six-token short prompt. Gate and up are 2,048 × 640, down is 640 × 2,048. Four 128-bit read ports accept up to eight in-order bursts each. Matrix traffic per phase and port falls from 43,520 to 21,760 accepted 16-byte beats. Fixed 24/12 denotes first read data eligible 24 clocks after AR and write response eligible 12 clocks after burst completion. Additional asymmetric stalls can extend the observed latency. The HP2 case suppresses new AR/R opportunities while honoring an already asserted RVALID. [Source spec and RTL](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/9fa0f04e1130053044b2fbd882ce179667afe32c/experiments/op17-pair)

**Numeric scope.** Each of six runs compares 4,096 gate FP32 values, 4,096 up FP32 values, 128 hidden Q8 blocks (4,352 bytes), 1,280 down FP32 trace values and 1,280 externally written FP32 values against the A53 projection callback. The 4,096 intermediate FP32 GEGLU products per run have a distinct reference: an independent scalar calculation using the captured gate/up values and pinned native GELU lookup table. Native down inputs directly check the post-GEGLU quantization bytes. Flipping the last bit of position 1’s hidden reference and final-output reference in separate tests produced the expected failures. The source receipt binds the native captures, exact weights, table, decoder descriptors, unchanged compute dependencies and the multicast region. [Probe and reference calculations](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/9fa0f04e1130053044b2fbd882ce179667afe32c/experiments/op17-pair)

**Visibility and retirement.** The test memory commits each burst when AW and every W beat have arrived. Earlier bursts can therefore be visible before the head retires. In nominal paired execution, the position-0 first/final visible cycles are 73,159/73,708, final B is 73,720 and head retirement is 73,722. Position 1 ends visibility at 74,316, receives final B at 74,328 and the pair retires at 74,330, measured from first issue at cycle 1. The monitor checks private slot ownership, all pending read and write work, and stable retirement under backpressure. It exercises successful AXI responses with disjoint per-position scratch. Atomic publication of the pair, ordering with other masters, error responses and reset recovery require separate contracts.

**Epoch clarification.** Both private completion tags were synthetic. The production decoder uses one session epoch across positions. The follow-on checks both wrappers and corrects the original source README’s descriptor-epoch attribution. [Epoch provenance and four-lane comparison](../fused-op17-four-lane/README.md#epoch-provenance-correction)

**Integration scope.** This experiment duplicates the physical compute heads and GEGLU/private staging while sharing identical read requests. The evidence applies to this isolated layer, two positions and these simulated responders. Full decoder execution, area or timing after integration, and a lower-area four-compute-lane op17 remain unmeasured in this checkpoint. [Prior isolated op16 results](../prefill-reuse-r26/README.md)

**Replay.** Run the commands below in this directory. The lightweight verifier compares every field from the six raw numeric logs with the receipt and independently checks stage order, byte ledgers and the recorded negatives. Repeating the native value comparisons requires the hash-bound private inputs and simulator described in the source release. The original numerical receipt SHA-256 is `1e9caad960f24451964832c05d9abdd243579f54417815503bdddfa2050f1b09`.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
```
