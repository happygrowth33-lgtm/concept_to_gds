# Four-lane fused op17 for two prompt positions

Four tagged arithmetic lanes completed the full layer-0 FFN for positions 0 and 1 in **81,440 simulated cycles** at fixed 24/12. The paired eight-lane control completed in 74,329 cycles and two serial four-lane commands took 147,309. Both paired designs read 4,177,920 matrix bytes. Four lanes cost 7,111 additional clocks (9.57%) versus eight under nominal service and only 63 clocks (0.07%) under the specified HP2 contention. These comparisons time first descriptor acceptance through final retirement acceptance. [Raw counters](raw) · [Immutable implementation](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/b99c4aa5ede2ba51d46decf0ee41a81c543a0ad0/experiments/op17-contexts)

| Simulation profile | Serial four lanes × 2 | Eight lanes, paired | Four lanes, paired |
| --- | ---: | ---: | ---: |
| 24 clocks to first R, 12 clocks to B | 147,309 | 74,329 | 81,440 |
| Independent channel stalls, 23-clock retirement hold | 149,526 | 75,501 | 81,654 |
| Same stalls plus HP2 blocked for 103 of every 509 clocks | 180,183 | 90,807 | 90,870 |

**Correctness and response fences.** Each profile checks 4,096 gate and 4,096 up FP32 outputs, 128 post-GEGLU Q8 blocks and 1,280 down FP32 outputs at both the internal and external-write boundaries against the A53 callback capture. The 4,096 prequantization GEGLU products match a separate scalar calculation using the captured gate/up and native GELU table. Mutations to the final position-1 hidden byte and final output word were detected. All paired runs retain 21,760 accepted weight beats per matrix and port, 1,376 activation bytes and 5,120 output bytes including 20 successful write responses. Each full output is visible before its final B and per-position completion. Position 0 completes before the first position-1 output burst becomes visible. In the nominal run the final responses occur at cycles 80,827 and 81,439. The combined ticket retires at cycle 81,441 after issue at cycle 1. [Tagged receipt](receipt.json) · [Eight-lane control](../fused-op17-prefill/README.md)

**Scratch for exactly two concurrent positions.** The table counts declared RTL array storage. Each position has private activation and destination space. The two original GEGLU bridges run alongside the four reused dot pipelines. Reader FIFOs and writer RAM are included here as array capacity. Small pipeline/partial-result registers, queue metadata and implementation granularity are outside these counts. [Top-level instances](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/b99c4aa5ede2ba51d46decf0ee41a81c543a0ad0/experiments/op17-contexts/op17_pair.sv) · [RTL declaration checks](verify.py)

| Buffer | Declared bytes | Calculation |
| --- | ---: | --- |
| Gate/up FP32 score banks | 32,768 | 2 positions × 2 projections × 4 banks × 512 words × 4 B |
| Hidden Q8 staging | 4,352 | 2 × 64 blocks × 34 B |
| Lane active/hidden banks | 17,408 | 4 lanes × 2 positions × 64 blocks × 34 B |
| Result writer RAM | 16,384 | 2 writers × 512 words × 16 B, of which 5,120 B are outputs |
| Reader data FIFOs | 8,192 | 4 × 128 beats × 16 B |

**Arithmetic-only area.** The earlier source-matched single-dot XCUP maps imply 28,176 raw LUTs, 7,016 FFs and 168 DSPs for four tagged dots, versus 50,288 LUTs, 11,872 FFs and 336 DSPs for eight native dots. The four-native-dot serial control has 25,144 LUTs, 5,936 FFs and 168 DSPs on this same basis. These are sums of standalone dot maps. Integrated area, placement, achievable frequency, full-graph scheduling and board throughput remain unmeasured. [Mapped primitive counts](../prefill-reuse-r26/four-lane-dot-area.json)

### Epoch provenance correction

The original eight-lane source README associated the two completion epochs with resolved decoder descriptors. In `expected.tsv`, zero-based columns 13 and 14 hold `first_key` and `visible_keys`. The private eight-lane wrapper explicitly supplies epochs 1 and 2 and its heads echo them. The four-lane wrapper generates the same synthetic tags as `base_position + h + 1`. The shared checker verifies each tag with its corresponding position and command index 30. The production scheduler instead latches one `begin_epoch` at session start and drives that epoch throughout both positions. These microbenchmarks establish private completion, numerical and traffic behavior. They do not exercise session-wide epoch propagation. [Source erratum](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/2b05fdcf8c849e3c750b4357706ede1b15933b72/experiments/op17-pair/README.md) · [Production epoch assignment](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/b99c4aa5ede2ba51d46decf0ee41a81c543a0ad0/designs/gemma_decoder/rtl/gemma_decoder.v)

Run these checks from this directory. The standard-library script joins the three raw logs with the previous six control runs and the earlier standalone dot area. If the source branch is present in this clone, adding `--source` also verifies the RTL array declarations, instance counts and epoch assignments directly at the pinned commit.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
python3 -B verify.py --source
```
