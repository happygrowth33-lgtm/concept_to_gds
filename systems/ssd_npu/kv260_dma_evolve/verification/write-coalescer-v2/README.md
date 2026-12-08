# R25 continuation — write coalescer v2

**Keep v2 outside img03.** V2 fixes the standalone write-address/write-data dependency, but the resident embedding engine waits for an AXI B response before advancing each logical write. Preserving that contract on the measured embedding command kept all 160 write responses and added 320 clocks (9.85%). The img03 physical candidate remains the two-line HP0 read transport at `692b0fa`. [PC1 comparison](pc1/receipt.json) · [Img03 binding](../resident-readline-r25/README.md)

## Fixed-latency PC1 RTL test

The test ran position 6, PC 1, opcode 2 with input token 9079 and 640 embedding elements. It used the R19 decoder's actual embedding endpoint and read-line transport. The responder imposed 24 clocks from AR to first R and 12 clocks from WLAST to B, with no independent backpressure. Reads returned a synthetic address-derived pattern. Clocks run from command handshake through retirement or the declared cutoff. The control exactly reproduced the recorded full-system PC1 time, the ordered local addresses, three read bursts, 48 read beats and all 160 write transactions. [Lifecycle testbench](pc1/lifecycle.sv) · [Measured source and fixture hashes](pc1/receipt.json)

| Adapter and outcome | Clocks | Logical writes accepted | B responses | Confirmed write bytes |
| --- | ---: | ---: | ---: | ---: |
| Original transport, normal retirement | 3,250 | 160 | 160 | 2,560 |
| V2 drained after each write, normal retirement | 3,570 | 160 | 160 | 2,560 |
| V2 drained only at command end, blocked at cutoff | 4,995 | 1 | 0 | 0 |
| Original transport, error at seventh B | 183 | 7 | 7 | 96 |
| V2 drained after each write, error at seventh B | 197 | 7 | 7 | 96 |

Draining every write produced the same bytes, addresses and failure boundary as the control. With a drain only at retirement, the producer waited for its first write response while the coalescer awaited another write or drain. Across the complete recorded feedback position, the 42,463 logical writes generated 42,463 physical B responses. An address-only regrouping yields 4,907 runs when fencing every read, or 2,679 when ignoring intervening reads. Either reduction would require a new producer completion and fault contract. These counts have no measured runtime attached. [Full trace accounting](pc1/README.md)

## Standalone implementation

V2 SHA-256 is `82983e62fec6703821a8146b21f0286c1237502fe53e2675acacbe6da72edb5d`. Its 15 seeded traffic runs comprised 98,798 accepted writes and 13,617 bursts across five subordinate policies. The independent control test covered W-before-AW, AW-before-W, simultaneous handshakes, zero and partial write strobes, a delayed B, faults, drain and coordinated reset. Depth-4 temporal induction passed for the selected aligned-word/byte-lane properties. Of eight mutated variants, seven had reachable failures in the producer's original formal checks and one was UNKNOWN. An independent depth-8 BMC reached the ignored-BRESP failure at step 6. Directed simulation rejected all eight. The matched standalone map changed from 115 to 109 logic LUTs, 49 to 50 FFs, and 10 to 11 RAM32M16 primitives. Scope is standalone RTL and an individual endpoint. Device timing, power and generation throughput for v2 remain unmeasured. [Assumptions, counters and proof scopes](standalone/README.md) · [Negative B-response witness](standalone/receipts/bresp-negative.json) · [Resource tables](standalone/receipts/area.json)

## Reproduction

Use Python 3.11+ and Icarus Verilog. The public PC1 checker restores the R19 capture files by checksum, regenerates the command deck from the same Git tensor-manifest object and rebuilds the five simulations. The repository needs the Git objects reachable from `experiment/hp0-readline-r19` and `integration/r25-m4-lines1-runtime`. Run the following in this directory.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B recheck_pc1.py
```

The standalone directory includes the HDL, assertions, traffic and mutation benches, raw proof records and reproduction commands. Its upstream project files retain their original text and source hashes. The 16-token reference at `d54636a` covers 21 input positions, 15 feedback edges and 121,936,452 ideal-memory clocks on older RTL. The img03 matched board bracket at `c2e3c52` records offline orchestration and rollback tests. Each has its own measurement boundary. [16-token reference](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/d54636a392d110a551993834e851b0f845bf8aa5/designs/gemma_decoder/tb/ffn4/evidence/short16.json) · [Board bracket](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/c2e3c524abde08c4776af25fff192808b1f50a93/experiments/kv260-full-runtime/resident4/board)
