# Resident Gemma exact vocabulary head and token gather

| ID | Contract |
| --- | --- |
| GHEAD-1 | Issue one resident op14 for a prequantized final normalized activation. Width 640, output rows 262144 on the deployed target. Accept an aligned 688-byte Q8 activation slot, read-only packed embedding/head weights (680 bytes per token), and a disjoint aligned token destination within low 2 GiB DDR. Snapshot index, epoch and position until completion handshakes. |
| GHEAD-2 | Fetch the activation once on KHH2 port zero, broadcast locally to the four row engines, then read four equal consecutive row partitions using the KHH2 128-bit AXI burst readers. Preserve row order within each partition. Weight rows are unpadded; each full shard is 16-byte aligned. Count actual accepted read beats. |
| GHEAD-3 | Evaluate every raw binary32 projection with the pinned native ARM Q8 arithmetic. Compare all finite logits, including negatives; ties (including signed zeros) choose the smallest global token ID. A non-finite operand scale or result raises a fault. This exact-search mode is independent of the legacy Q40 margin certificate and supports greedy decoding only. |
| GHEAD-4 | After the full vocabulary and all outstanding reads complete successfully, issue one 4-byte little-endian token write (WSTRB=0x000f) to the resident output address. Retire success and present the selected ID only after an OKAY write response. A precommit fault performs no write; a write-response fault requires discarding the attempted result. Flush in-flight compute after a fault and allow the next command. |
| GHEAD-5 | Compare visible score words and committed token against native graph captures, bank-local/global ties and near ties, and exercise DDR stalls, AXI errors, invalid descriptors and backpressure on retirement. Track offline evidence separately from deployment. |

## Integration

The resident profile fuses head and gather into op14 with width 640, rows 262144 and a 4-byte destination token. The head input is the exact normalized and quantized Q8 vector produced by the preceding descriptor. Inputs carry the command index, epoch and decode position. Zero-extend the 18-bit retired token into the resident sequencer's token field. Hold the descriptor until cmd_ready, then wait for retire_valid and check retire_fault and matching tag. The hardware snapshots inputs on acceptance. A new descriptor is accepted after the previous retirement handshake. Reset is synchronous for compute and must occur with the AXI subsystem quiescent. The operation implements greedy selection with native score ties resolved by least ID. An application using a different sampler must use its corresponding operator.

Capability 0x48455801 identifies the endpoint. It uses the existing four KHH2 kv_hp_reader modules for the AXI read traffic and adds a single write channel. Four raw-float engines replace the Q40 tile, MMIO register reader and host certification on this profile. The older four-port KHH2 image remains a separate implementation. The selected fabric must route one owner of the four read channels and the return writer; sharing a physical HP port with the body requires arbitration outside this module. Each port occupies a low-to-high contiguous slice of the packed interface as documented in rtl/gemma_resident_head.sv. The endpoint does not assume a specific achieved clock.

All shards contain exactly 65536 rows, in global token order. Port zero reads 688 activation bytes before any weight burst launches. Internal broadcast supplies all four engines; each then reads 44,564,480 bytes from its disjoint partition. This gives a total of **178,258,608 input bytes** and **four output bytes** per successful command. The acceptance check records handshakes on the actual AXI interfaces.

The numerical choice is deliberate. A narrow winning margin in the legacy Q40 filter cannot establish exact order for all cases. The resident profile instead evaluates every row with the verified native FP32 core for all margins. Production host software never contributes a score, certificate or fallback row. Inputs with a nonfinite scale and results with a nonfinite score fail the descriptor. A write error can leave the destination uncertain, so a failed completion never delivers a valid token. An OKAY response defines completion in this AXI transaction model; cache coherency and durable storage are outside this boundary.

## Regression

From this design directory on a machine with Python, Verilator and a C++ compiler:

```sh
python3 tb/fixtures.py /path/to/full-runtime-data /tmp/new-head-fixtures
BUILD=/tmp/new-head-directed tb/replay.sh 64 /tmp/new-head-fixtures
BUILD=/tmp/new-head-full tb/replay.sh 262144 /tmp/new-head-fixtures
yosys -Q -T -s tb/map.ys
```

The native graph capture fixes all input activation and output-score bytes for two model positions. The fixture generator checks the tied weights and trace SHA-256 before picking rows. The 64-row configuration uses actual model rows deliberately remapped to place three tied winners across ports, two candidate winners one binary32 ULP apart or a maximum among all-negative logits. It tests AXI errors and arithmetic faults before a successful restart, using the same instance throughout. The full configuration uses the entire unmodified vocabulary in native token order and compares each emitted score before checking the final output write. The bus fixture holds accepted R and pending AW/W stable, checks 4 KiB burst boundaries and per-port bounds, checks retirement tags, and delays retirement acceptance. [Directed cases](evidence/directed.log) and [input selection](evidence/fixtures.json).

The independent Linux check builds tb/native.c with cc -O2 -ldl on ARM Linux, then calls native LIBGGML_CPU ACT_FILE HEAD_FILE and hashes stdout. It exercises the exported GGML kernel from the board's frozen user-space package on an ARM Linux VM. No physical board or Vivado tool is accessed by this regression.

Yosys estimated 26,823 logic cells for this isolated four-port endpoint and mapped 168 DSP48E2, eight RAMB36E2 and 9,696 FDRE. Clock timing, physical packing alongside other kernels and board token/s require route and deployment. [Open-source mapping](evidence/mapping.log).

A 16-step bounded check covered one outstanding command, stable retirement metadata under backpressure, independent AW/W acceptance, one write per command, requiring a successful B response before successful retirement, and zero token ID on failed retirement. The read engines, arithmetic outputs and two read-count predicates were abstracted; a separate witness reached successful retirement with acknowledged data at step 15. Bus simulation covers the concrete byte counts and numerical behavior. Reproduce with `yosys -Q -T -s formal/check.ys`. [Formal proof and witness](evidence/formal.log).

## Full vocabulary result

| Frozen model position | Independent scores compared | Retired token | Simulated clocks | AXI read / write bytes |
| --- | ---: | ---: | ---: | --- |
| Last prompt position | 262,144 | 9,079 | 3,145,805 | 178,258,608 / 4 |
| Following decode position | 262,144 | 236,761 | 3,145,803 | 178,258,608 / 4 |

The RTL matched all 524,288 binary32 logits and delivered the two native greedy tokens in order. Both checks used captured upstream activations from the full model. The pinned Linux board-package CPU kernel independently reproduced the complete raw-score hashes for both positions. The two-per-position comparisons exercise the entire vocabulary, while full graph generation of the activation and board-level sustained decode remain separate gates. These counters belong only to the head endpoint and include the artificial memory schedule of the bus test. [Full RTL bus replay](evidence/full-head.log) and [board-package reference hashes](evidence/native-linux.sha256).

## Four-port native FFN on the shared lanes (op17)

The decoder's fused FFN command runs on the same four readers and FP32 lanes as
the head (op14) and native projection (op16). It replaces the single-lane HP2
engine and reads the three matrices where the packed projection arena already
holds them.

| ID | Contract |
| --- | --- |
| GFFN-1 | Accept op17 with width 640 and rows 640 when built with four body ports. `src0` is the 688-byte Q8 activation slot. `src1` is the gate matrix immediately followed by the up matrix (2 × 1,392,640 bytes). `src2` is the down matrix (1,392,640 bytes). `dst` receives 2,560 bytes. Every address is 16-byte aligned and below 2 GiB. The destination is disjoint from all three sources, and the activation and the two weight spans are pairwise disjoint. Any other descriptor retires with a fault and no AXI traffic. |
| GFFN-2 | Read the activation once on port 0. Then read gate, up and down in that order, each as four equal consecutive row shards, one per port: 348,160 bytes per port per matrix, covering 512, 512 and 160 rows. A matrix starts only after every row of the previous one is scored and its readers have finished. A successful command accepts exactly 4,178,608 read bytes. |
| GFFN-3 | Gate and up rows use the unchanged native Q8 row engine. GEGLU and the Q8 repack use the unchanged `gemma_ffn_fp32_bridge` with the compressed board-calibrated GELU table. Row r of gate pairs with row r of up. Each 32-channel block is formed from consecutive rows and is independent of the others, so blocks are computed round-robin across the four shards while up is still streaming. The 64 hidden blocks are staged on chip and loaded into the lanes in block order after the up matrix completes. Down rows use the same lanes with that 64-block activation. |
| GFFN-4 | Hold the 640 results on chip until every read response is known and no fault is pending. Write 160 full beats through the single write channel. Report success only after the last OKAY write response. A read error in any stream, a nonfinite operand scale or score, an overflowed hidden block scale, or a write error gives a failed retirement. A fault before commit writes nothing. The next command is accepted without reset. |
| GFFN-5 | The linked decoder dispatches op17 to this endpoint and builds no HP2 FFN mode. The command ROM addresses gate, up and down in the projection arena. Region seven shrinks from the 75,202,560-byte fused copy to a 16-byte reserved slot that no command addresses. Deck compilation fails if gate and up are not adjacent for any layer. |
| GFFN-6 | Compare every gate, up and down score, every hidden Q8 block and every written word with the native A53 capture on the real GGUF bytes. Record accepted read bytes per port and per matrix. Compare cycles and DDR bytes with the HP2 baseline on the same request through the full linked top. |

`ffn_phase` reports the matrix being scored on `trace_valid`. The
`ffn_hidden_*` outputs show the 64 blocks as they are loaded into the lanes.
The linked top leaves these trace outputs unconnected.

Assumptions and open points:

- Gate and up are adjacent in the pinned GGUF and in the packed arena for all 18 layers. A packer that separates them needs a third source address, which the 10-word descriptor does not have.
- Hidden staging is a 64 × 272-bit distributed memory. Each lane's activation memory keeps one write port.
- The command and retirement tags, byte counts and profile ID are unchanged. A driver that sizes region seven from the old profile must use the new arena table.
