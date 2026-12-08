# Four-port op16 for two prompt positions

The private two-head microbenchmark completed both 2048-row layer-0 gate projections in **28,654 clocks** on the 24/12 responder; two calls through the same binary’s single-head path took **53,275 clocks**. Both configurations matched all 4,096 A53 F32 output words. The accelerator under measurement is this isolated op16 subsystem. Neither command dispatch by the complete decoder nor board throughput was measured. [Contract](spec.md)

| Two-position workload | Two serial B1 commands, 4 lanes | One private B2 command, 8 lanes |
| --- | ---: | ---: |
| No added stalls | 53,275 clocks | 28,654 clocks |
| Deterministic extra stalls | 53,649 clocks | 29,023 clocks |
| Weight bytes over four HP ports | 2,785,280 | 1,392,640 |
| Activation bytes via HP0 | 1,376 | 1,376 |
| Written result bytes | 16,384 | 16,384 |
| Physical AW / W / B handshakes | 64 / 1,024 / 64 | 64 / 1,024 / 64 |

The same four 128-bit read ports and shared write port serve both configurations. Each read port has at most eight bursts outstanding, each burst has at most 16 beats and stays on one 4 KiB page. The first R is eligible 24 ticks after its AR; a B is eligible 12 ticks after both AW and the final W have arrived. Pair mode fetches both activations serially, requires identical weight AR address and length at both heads, multicasts each accepted weight beat and gives each head exclusive use of the write port until its last B. It takes one private command to run both heads. The baseline launches its second B1 one clock after the first retirement. [Private controller](op16_pair.sv) · [AXI measurement](bench.cpp)

In the unstalled run, B1 issued at tick 1 and retired at 26,638. Its second command issued at 26,639 and retired at 53,276. B2’s first weight beat arrived at tick 168 and its last arrived at 24,634 on each HP port. Write handshakes spanned 24,755–28,641; final retirement occurred at 28,655. All physical W data and row order were checked against the A53 record for graph 0, step 36, prompt positions 0 and 1. Flipping a bit in the last word of the second reference forced a failure. The receipt supplies per-port cycles, AR counts, backpressure and stage boundaries.

The B2 design contains two complete head instances. For a preserved-macro area estimate we verified the compiled source inputs of an existing Xilinx-family mapping of the full-function head, then mapped just the private controller with one versus two opaque copies of that head. B1 glue used 2 raw LUTs; B2 glue used 526 raw LUTs and 8 FFs. Each separately mapped full-function head used 38,896 raw LUTs, 10,844 FFs, 173 DSP48E2, 15 RAMB18E2 and 17 RAMB36E2. The addition assumes separately preserved macros. Whole-hierarchy constant propagation, op16-only specialization, common subexpression sharing and routed timing could change the result. Physical fit remains unmeasured. [Area methodology](area.py)

This successful-response microbenchmark fixes the shape and excludes public scheduling, concurrent command owners, malformed descriptors, bus faults and restart. Its paired read handshakes rely on the native readers’ registered ready/valid behavior. The parent decoder and its public interfaces are unchanged.

## Reproduce

In this directory, with access to the private recorded A53 capture and packed arena, choose a new absolute directory for the build and results.

```sh
out=$(mktemp -d)
bash build.sh "$out/sim"
python3 -B measure.py "$out/sim" ../../../board/public-ffn-native/short.proj.bin ../../../full-runtime-data/segments/projections.bin "$out/results"
python3 -B area.py ../../../ffn4-exact-run/map-final "$out/area"
```

The simulation uses a single Verilator thread and one build worker. The captures and private weights stay outside the repository.
