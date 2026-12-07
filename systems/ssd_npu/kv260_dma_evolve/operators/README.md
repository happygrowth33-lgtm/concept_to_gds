# Operator experiments before full-system integration

| Operator | Measured scope | Source and decision |
|---|---|---|
| Streaming RMSNorm, RoPE, residual add, embedding scale and Q scale | RTL simulation on real first-decode activations of short and storage requests across 18 layers, including upstream/downstream stalls | Local source `bde9d92983c7a415bbe5fd8689a3b4ce18b7c4f5`. Check the [per-operation exact results and resource mapping](vector-ops.json). Integration and board timing remain open. |
| Grouped-query attention, first serial version | 1,008 layer/position cases, 1,032,192 values versus reference. Decode cases all bit-equal. Two prefill values exceeded the fixed numerical tolerance; largest absolute error 0.00003409292549. | Local source `13da1f565e9ca01ab793efca18eb3ad85d019d26`. This version fails the numeric gate. Retain it for comparison with later candidates. [Complete scalar error summary](gqa-first.json). |
| One-token gate/up, GELU and down projection | Fused FFN design source `7c49b725bab3100d739e82dfaf5a2ec5e94867ba`. Its compact-ROM successor at `4f035d409` has its own mapping. | The [Claude engineering receipt](../peers/claude-fused.json) counts one provider iteration. Complete integrated token rate and device utilization require the top-level image and board trace. |

These isolated evaluations cover different tensor boundaries and use different source references. Their operation counts, timing, or resource estimates cannot be aggregated into a physical Gemma token rate.

### Grouped Q/K/V and multi-layer runtime

Runtime candidate `241c722aff7c36df6baec5e341cd80a3c33f8e46` adds grouped Q/K/V to Gen2 `c9e67194ca643f0ce190de332088387fd52e2093`. Its three Linux ARM runtime libraries are archived together with SHA-256 `7d49c660341e9144ffa4f9abd6b23a41a773a2710a27e63990061534ace891a1`. The ARM converter checked 1,033,632 integer-oracle words and 315,392 real saved scores across two modes. A 19-position software-model trial qualified 54 Q/K/V tile commands, 525,312 rows, all 16 generated token IDs and delivered bytes. Exact physical outputs and speed require a new hardware acquisition. [Converter check](elf-converter.json) · [Software-model holdout](holdout.json).

### GQA revision 4, independent target checks

Revision `c4f058e4e7defbfeb67e0eff13d2fe8f6a7a046e` changes the GQA RTL. Both regular and stalled RTL simulations reproduced all 43,008 physically captured Cortex-A53 auto-Flash output words across 42 independently sampled rows. The 1,032,192-value and separate 147,456-value replays matched the updated A53-compatible **C model**, with source digests and counts in their reports. These three checks cover different domains. The prior Apple-host failure belongs to the earlier revision and different oracle. The component simulation cannot establish bit equality of the whole integrated accelerator or physical tokens/s. [Independent native-capture gate](gqa-r4/a53-rtl-r4-candidate.json) · [1,008-case C replay](gqa-r4/r4-physicalcases.json) · [144-case peer replay](gqa-r4/r4-claudephysical.json).

The R4 Yosys mapping reports 63,852 LUT1–6 primitive cells, 41,497 estimated logic cells, 88 DSP48E2s, 9 RAMB18E2s and 21,473 MUXF7s. This excludes top-level place, route and loading. [Native mapping report](gqa-r4/r4-mapping.json).

The fused FFN at source `5e780899` and grouped-Q/K/V runtime at `79dc6ee281f89c487ef0adc9a15e386f4e838de1` also have fresh independent component evidence. [A53 FFN layer coverage](a53-all-layers.json) · [Four ARM ELF graph runs](linux-arm-graph.json).

### Folded exponent and streamed GQA output

Source `c0f9da477099c20f8344a81d12524698144f6406` folds the exponent datapath, streams the output and rejects nonfinite input at its terminal gate. Yosys maps 52,512 LUT1–6 primitive cells, 34,937 estimated logic cells, 24 DSPs and 9 RAMB18s. For the studied 18-layer 7-key/29-key cases, simulation consumed 115,560/356,724 cycles. Clock-dependent time is a projection until the integrated design routes and runs. R4 and R7 have separate result sets. [Mapping](gqa-r7/r7-mapping.json) · [C-model replay](gqa-r7/r7-physicalcases.json) · [Bounded proof](gqa-r7/formal-r7.log) · [Cycle accounting](gqa-r7/look-cycles.json).

Exact FFN source `1b5897c0611705f320b5f8ebed7850ce257129e3` passes isolated arithmetic checks on 121 layer/position inputs from the native target. It reproduced 495,616 gate/up float values, 247,808 hidden codes and 77,440 down floats. The distinct DMA shell test measures transport legality, numerical payloads and completion. [Exact arithmetic](exact-ffn/native-result.json) · [DMA comparison](exact-ffn/matched-dma.json) · [Resource estimate](exact-ffn/shared-utilization.json). The [native attention panel](gqa-r7/attention-results.json) also qualifies the folded variants on 43,008 actual A53 outputs in each of the regular/stalled replay modes.

An independent [BODY4 runtime study](weight-residency/README.md) checks a resident-weight catalogue and polling choices. Its 126 projection tensors contain 106,536,960 bytes. Staging the weights once per open epoch changes uploads from userspace, while each full forward still reads the weights through DDR. The host GGML device double and command-latency hypotheses are recorded separately from physical throughput. Source `c78fb92b7be86f84e2093b442a6949eca1939f2a`.

### Native rounding of RoPE and the attention denominator

A CPU-only run on the KV260 against the delivered KHH1 libraries compared 7,036,544 words across 3,784 nodes of one short 8-token request with 0 bit mismatches when RoPE and the attention denominator use their fused candidate 1. The unfused forms differ on 47,236 of 299,520 RoPE words and 5,808 of 239,616 attention words. The earlier Apple replays of 210,182,144 and 463,057,280 words used a contraction-off library and select the unfused forms, so they qualify operator order and long contexts while this receipt qualifies target rounding for its one request. [Receipt, provenance and exceptions](full-npu/target/rounding/README.md).
