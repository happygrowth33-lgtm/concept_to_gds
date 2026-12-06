# KV260 compute width and clock sweep

The existing two-port KHH1 head sustained **29.78 useful Q8 MAC/cycle** at 213⅓ MHz. The model predicts an ideal two-port Q8 stream carries 30.12 MAC/cycle, including the 2-byte scale per 32 weights. The measured 6.7511 GB/s and 6.3540 GMAC/s calibrate this streaming assumption for a contiguous output head. FFN operator time and attention operator time require separate measurements. [Physical calibration](head-calibration.csv) · [Input digests](head-sources.json)

## Decode and prefill

The following knees are the useful MAC/cycle needed to consume the available memory traffic with all required arithmetic throughput sustained. These samples use 80% HP wire efficiency, common memory/compute clock 200 MHz, and a hypothetical 12 GB/s aggregate DDR limit. Each 128-bit port supplies 16 bytes/cycle before losses. Two ports here deliver 5.12 GB/s, four deliver 10.24 GB/s.

| Component, all 18 layers | MAC/streamed byte | Two-port knee | Four-port knee | First four-port width in sweep at or above knee |
|---|---:|---:|---:|---:|
| One-position decode, dense FFN | 0.9412 | 24.1 | 48.2 | 64 |
| Decode QK and PV, reusing FP16 K/V across four query heads | 2 | 51.2 | 102.4 | 128 |
| Dense FFN, 8 prompt positions per reused weight | 7.5294 | 192.8 | 385.5 | 512 |
| Dense FFN, 32 prompt positions per reused weight | 30.1176 | 771.0 | 1,542.0 | Above 512 |

One decode position reads 75,202,560 FFN weight bytes for 70,778,880 INT8 products across all layers. At 4 HP/200 MHz/80%, going from 32 to 64 useful MAC/cycle lowers the modeled FFN dense time from **11.059 to 7.344 ms**. The 128- and 512-wide cases share that memory floor. At 512 useful MAC/cycle, idealized batches of 8 and 32 prompt positions reach **0.918 and 0.691 ms per position**. Those numbers amortize each weight fetch across the batch and require simultaneous activation delivery. Barriers between layers, partial final tiles, activation quantization, dequantization, nonlinearities and intermediate writes add time.

Attention at context 32 needs 589,824 cache bytes and 1,179,648 MACs per query, and at context 512 it needs 9,437,184 bytes and 18,874,368 MACs. Both put the ideal four-port knee at 102.4 MAC/cycle in this scenario. At width 128 the respective minimum times are **0.058 and 0.922 ms**. Scores still require scaling, masking, reduction, exponentiation and normalization. A stable online implementation can require additional rescaling products; a multipass implementation can reread cache data. Duplicating reads for each head divides the two-MAC/byte intensity by four. Additional CPU traffic or DMA scheduling can also reduce useful bandwidth.

## Clock versus bandwidth

At 4 HP and 80% wire efficiency, the assumed 12 GB/s useful DDR cap gives the following results when each pipeline supplies at least its memory knee. At 100% interface efficiency the same cap binds already at 200 MHz. The [complete matrix](capacity-matrix.csv) includes 50%, 80%, and 100% HP efficiencies and three independent DDR caps.

| Common clock (MHz) | 150 | 175 | 200 | 213⅓ | 225 | 250 |
|---|---:|---:|---:|---:|---:|---:|
| Supplied bandwidth (GB/s) | 7.68 | 8.96 | 10.24 | 10.923 | 11.52 | 12.00 |
| Dense FFN decode lower bound (ms) | 9.792 | 8.393 | 7.344 | 6.885 | 6.528 | 6.267 |

The measured 2 HP head increased from 6.3846 GB/s at 200 MHz to 6.7511 GB/s at 213⅓ MHz. Its post-route setup margin fell from +0.344 ns to +0.032 ns, with +0.011 ns hold slack at both clocks. These two routes used 13,954/117,120 LUTs, 9,117/234,240 FFs, 4/1,248 DSPs, 4/144 block RAM tiles, and 0/64 URAMs. The 225 and 250 MHz rows represent what additional clock would buy if a new design met timing. The execution-time lower bound is the larger of bytes/bandwidth and MACs/compute rate. No separate legacy stage times or application token rates enter the model.

## Resource experiment

A scalar INT8 dot tree with a registered product and a register at every balanced-tree level accepted one input vector per cycle in simulation. Yosys 0.64 mapped this isolated arithmetic block with `synth_xilinx -family xcup -noiopad -noclkbuf`; each width passed 104 signed deterministic vectors, including extrema. Physical scheduling and sustained useful MACs depend on operand and result transport. [Mapped counts](mapped-int8.csv) · [Full verification and synthesis evidence](mapping)

| INT8 products per cycle | DSP48E2 | LUT primitives | FF | Registered stages |
|---:|---:|---:|---:|---:|
| 16 | 16 | 252 | 524 | 5 |
| 32 | 32 | 527 | 1,075 | 6 |
| 64 | 64 | 1,082 | 2,186 | 7 |
| 128 | 128 | 2,201 | 4,425 | 8 |
| 256 | 256 | 4,456 | 8,936 | 9 |
| 512 | 512 | 8,999 | 18,023 | 10 |

The 512-product result uses 41.0% of device DSPs in this mapping and takes two 512-byte uncompressed vectors per cycle at the arithmetic interface. At 200 MHz that is 204.8 GB/s of operand delivery before any reuse. A prefill engine must supply those operands through weight broadcast and activation banks. This simple tree produces a single integer sum; an exact Q8_0 implementation must keep block partitions and reduction order, apply scales to each 32-element group, and accumulate in the prescribed floating representation. The routed two-tile KHH1 design used 4 DSPs while its standalone Yosys estimate used 72 DSPs. Differences in mapper and top-level scope preclude a universal DSPs-per-lane conversion. [Archived comparison](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/0f767178ce59327ea6affdf01614d11ad1678bc1/systems/ssd_npu/kv260_max_campaign/README.md)

FP16 cache storage changes the input bytes. A useful attention MAC also requires the chosen floating multiply/accumulate precision and rounding order. Floating-point alignment, normalization, exponent handling and softmax have separate hardware costs. Resource utilization, achieving an initiation interval of one, and Fmax of complete FP attention and Q8 FFN designs are open. Arbitration, bank conflicts, buffering, operand fanout, partial sums and backpressure require end-to-end kernel RTL and timing reports. The model's compute axis is a sustained throughput assumption for the relevant arithmetic type.

## Reproduce

Run in this directory. Python uses the standard library. Calibration additionally requires access to the pinned Git ledger commit; the two other commands run independently of that archive. All three write their outputs in this directory.

```sh
python3 capacity_model.py
python3 calibrate_capacity.py
python3 map_capacity.py
```

The first command checks 4,536 cases including count, reuse, capped and uncapped operating points, plus the independent time-domain lower bound. The second extracts archived counters and timing/resources with SHA-256 digests and checks Q8 MACs per streamed byte. The third runs Icarus and Yosys for all six widths. The [specification](capacity-spec.md) records excluded operations and workload dimensions. Gemma metadata in the local Ollama model log reported 18 layers, width 640, FFN width 2048, four Q heads, one KV head, K/V width 256, and a sliding window of 512. The pinned runtime implements five sliding layers then one full-attention layer.

CAP-1 through CAP-4 and CAP-6 are exercised by the analytical sweep and its independent checks. CAP-5 is covered by the archived head extraction, six INT8 simulations and six architecture-specific mappings. No AXI transport, DDR servicing, place-and-route timing or floating datapath is exercised by the standalone dot test.
