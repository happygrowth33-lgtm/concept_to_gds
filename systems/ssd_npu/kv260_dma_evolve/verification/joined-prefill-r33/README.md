# R33 paired decoder verification

The joined paired decoder elaborated as the complete 69-file MMIO top. In a separate bounded simulation, the actual scheduler and four tagged arithmetic lanes matched all **5,632 native FP32 output words** across five layer-0 commands for prompt positions 0 and 1 under each of two memory profiles. The 18-layer dispatch sequence was verified. Endpoint arithmetic outside these five commands and the KV-copy acknowledgement were supplied by the bounded bench. The gather value in this test was injected. Full-network paired numerical execution, full-workload cycles, physical timing and board throughput remain unmeasured at this checkpoint. [Joined source and reproducible checks](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/1854687bb9ca286d8d3d24bf9cd26e550114317b/experiments/joined-prefill)

| Actual layer-0 command, two positions | 24/12 cycles | Additional stalls including HP2 | Native FP32 outputs per profile |
| --- | ---: | ---: | ---: |
| Q, PC5 | 15,959 | 17,130 | 2,048 |
| K, PC6 | 4,127 | 4,478 | 512 |
| V, PC7 | 4,127 | 4,517 | 512 |
| O, PC25 | 14,093 | 16,430 | 1,280 |
| Fused FFN, PC30 | 81,440 | 90,837 | 1,280 |

Both traces contain 1,543 physical dispatches, 90 shared-weight groups and 1,633 logical retirements including startup. The pair is followed by scalar position 2. All carry session epoch 9. The public checker reconstructs the dispatch order from the archived scalar descriptors and verifies both logs. The independent rerun also reconstructed all 27 private fixture inputs from the unmodified A53 capture or packed weight arena and checked their SHA-256 values before executing the compiled bounded model. Both raw traces reproduced byte-for-byte. [Native fixture bindings](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/1854687bb9ca286d8d3d24bf9cd26e550114317b/experiments/joined-prefill/evidence/joined-cut.json) · [Reference schedule](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/a8c522b2f91e7f99804b7b3b16c75aeecd074c09/experiments/prefill-schedule/README.md)

**Publication and recovery.** Three separately rerun RTL tests covered the sliding 511/512 boundary, global rows, prior reads and cursor rewind. The overlay staged 2,304 private KV beats. Position 511’s 1,152 publication writes received B responses before its success was reported. A position-512 B error at beat 502 preserved the first success and poisoned the session. Raw DDR observers can see previously acknowledged writes, including a partial overwrite of the old sliding-history slot. The poisoned session rejects further same-epoch work. A fresh BEGIN starts from position zero. For a later-position compute fault before publication, recovery instead restores all 18 cursor lengths, replays the first position from the last committed prefix, and reports the second-position failure. [Boundary receipts](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/1854687bb9ca286d8d3d24bf9cd26e550114317b/experiments/joined-prefill/evidence/gates.json)

**Endpoint fault controls.** The independent 32-case synthetic endpoint suite checked reader cancellation, draining delayed responses, write-fence masks and early descriptor rejection. The pre-fix endpoint passed 9/32; the fixed endpoint passed 32/32 with the same final stimulus. The first post-fix run scored 31/32 because cancellation occurred before the lane-stall coverage threshold. Delaying injection reached the intended covered state. The earlier result is archived separately. The verifier checked all 25 RTL/include/ROM hashes at each revision. Independent execution reproduced both final cases tables, raw handshake event logs and exit statuses. [Endpoint regression](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/7c77b9a95cc6e600c5f6f39df79bdece97e8db20/experiments/paired-fault-review) · [Fixed RTL](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/4534987ad578ca9f0c6930bd65a8898b5a5918aa/designs/gemma_decoder/rtl)

Run the following in this directory for the public traces. Native numerical replay additionally requires the input files bound in the joined receipt. The linked source includes separate commands for elaboration, boundary tests and the bounded run.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
```
