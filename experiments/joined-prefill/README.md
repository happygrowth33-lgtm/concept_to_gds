# Joined decoder prefill candidate

The img03 decoder now has an optional two-known-position command on its existing AXI-Lite and four HP interfaces. Doorbells 1 and 2 retain BEGIN and scalar TOKEN. Doorbell 3 accepts the current token ID/position, the subsequent known ID at register 0x80, an additional 90,112-byte scratch base at 0x84, and the original gather bit for the second position. Both descriptors use the BEGIN epoch. The second position's scratch must be distinct from every arena. Register 0x88 bit 0 records successful first-position publication and bit 1 records successful second-position publication. The first position produces no gather. Subsequent singleton prefill and dependent decode use the existing scalar command.

The checked img03 ROM drives every operand and shape. The new route shares four tagged arithmetic pipelines across Q, K, V, O and fused gate/up/GEGLU/down operations in each of the 18 layers. Each remaining descriptor goes to its normal scalar endpoint with that position's resolved addresses, RoPE position and causal bounds. Native scalar head and paired head both exist in this candidate top; only the selected route runs. Simulation-cycle comparisons cover active arithmetic; synthesizing the complete candidate must account for both instantiations, two additional GEGLU bridges, shadow RAM and routing.

## Bounded execution

| Layer-0 shared descriptor | Fixed 24/12 clocks | Extra stalls including asymmetric HP2 | External output FP32 words, both positions |
|---|---:|---:|---:|
| Q, PC 5 | 15,959 | 17,130 | 2,048 |
| K, PC 6 | 4,127 | 4,478 | 512 |
| V, PC 7 | 4,127 | 4,517 | 512 |
| O, PC 25 | 14,093 | 16,430 | 1,280 |
| Fused FFN, PC 30 | 81,440 | 90,837 | 1,280 |

These handshakes run the actual ROM scheduler, native port router, tagged head, four native AXI readers and serialized write responses. The input to each measured cut is the corresponding capture from the same A53 run. All 5,632 output words matched exactly in both profiles. The bounded test checks the complete 18-layer order of a pair followed by scalar position 2 against a8c522b2; endpoint arithmetic outside the five listed commands and the copy acknowledgement are supplied by the testbench. The gather ID in that specific ordering test is an injected value. The full MMIO top elaborated with the frozen img03 RTL dependencies and existing deck. The source-identified full-device job is separate.

## Visibility and recovery

The inline local-memory overlay stages 2 × 18 × 1,024 bytes of KV. It forwards each complete speculative row to its own position and later permitted queries. The ROM orders each position's append/attention before the next position can overwrite a needed ring slot. Publication copies 1,152 aligned beats per position, in layer order, waiting for every physical write response. Each successful position gets a distinct acknowledgement. Result bytes can be produced in private scratch earlier.

A later-position computation failure before any public KV copy replays the first position from the prior prefix. A trusted rewind restores all 18 native movement cursors, the saved base and the BEGIN epoch. Once publication has begun, a failing public response poisons the session. Acknowledged DDR writes remain visible to raw host inspection. In the 511/512 test all position-511 rows remained byte-correct; part of the old sliding-history slot was overwritten by position 512. Same-epoch access failed before issuing work. A new BEGIN starts at position zero. Positional public success is monotonic across a second-position fault.

Independent adversarial endpoint checks exercised early range rejection, ordered output B masks, cancellation on physical read error, a held AR, a delayed peer RLAST and a fully stalled arithmetic pipeline. The endpoint reports successful write fences separately from later faults. Per-reader cancellation is disabled for original scalar clients.

## Reproduction

The absolute output paths must be new. Build commands use one worker. Set D to the campaign evidence directory. The full replay uses the same seven-arenas fixture and 24/12 memory harness as the frozen scalar comparison. The full harness adds ordered output sampling and a private host scratch allocation. Its numerical tests compare primary native captures separately from K/V data captured on a different board run.

```sh
python3 experiments/joined-prefill/lint.py "$D/physical/resident-ffn4-rope-m4-img03-stage" "$OUT/lint"
python3 experiments/joined-prefill/run.py "$D" "$OUT/cut"
experiments/joined-prefill/check_boundaries.sh "$D/physical/resident-ffn4-rope-m4-img03-stage" "$OUT/boundaries"
python3 experiments/joined-prefill/full/build.py "$D/physical/resident-ffn4-rope-m4-img03-stage" "$OUT/binary"
```
