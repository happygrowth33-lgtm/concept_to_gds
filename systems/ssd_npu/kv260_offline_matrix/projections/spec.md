# Gemma 3 270M Q8_0 dense linear projections

An offline, single-token operator study at the Q8 matvec boundary. Use layer 0 of the locally archived GGUF and the first single-token decode following the short frozen prompt. The host quantizes each 640-element input once per command. All 32 signed integer products and both stored binary16 scales participate in every block. Each result is a signed 64-bit integer with LSB 2^-40.

| ID | Acceptance condition |
| --- | --- |
| PROJ-01 | Read actual GGUF Q8_0 weight bytes and actual llama.cpp decode inputs and outputs. Verify 640 inputs and output counts of 2048 gate, 2048 up, 1024 query, 256 key and 256 value. |
| PROJ-02 | For every row, output the sum of the 20 block terms, each rounded toward negative infinity after scaling by 2^40. Compare bit-for-bit with an independent per-block integer or exact binary arithmetic oracle. |
| PROJ-03 | Compare de-scaled RTL results with captured host CPU float32 results. Require absolute error at most 1e-5 + 1e-5 times the magnitude of the CPU result, reporting maximum absolute error and bit-exact float32 counts per group. |
| PROJ-04 | Single clock. Synchronous active-low reset clears busy and row-valid. A one-cycle start in idle latches row count and row base. Transfer 16 bytes only on valid and ready. Emit exactly one indexed result per weight row, then a one-cycle completion pulse. The result consumer accepts every valid cycle. Exclude stalls caused by a downstream FIFO from latency. |
| PROJ-05 | Exercise one launch per projection and one launch per multi-projection group on the same single tile. Reuse one activation across gate/up or query/key/value. Record accepted beats, input bytes, dense output payload bytes, first/last output cycles and command latency. Record the shared-input check across the original CPU calls. |
| PROJ-06 | Check zero rows, odd row padding, signed values, all-zero activation, negative binary16 scale, tiny scales that exercise flooring, and reproducible source stalls. Use a timeout and check committed row order, flags and counts. |

The single tile consumes 43 activation beats (680 bytes and 8 pad bytes) and a contiguous stream of 680-byte weight rows padded once to 16 bytes at end of command. Grouping can avoid launches, activation reloads and padding. A multi-port design could overlap row streams but needs extra tiles and transport bandwidth. Here latency starts on the accepted start and ends on observed done. Count input bytes on the ready/valid interface. A dense vector entry occupies eight bytes. Weight packing occurs before the simulated boundary.

The input group excludes FFN GELU/multiply/down and excludes Q/K norm, RoPE and attention after the QKV linears. No AXI DMA, result store, live inference backend, PL clock implementation or measured board latency belongs to this test. An open question is how to transport discontinuous GGUF weight regions efficiently while depositing dense float32 results back in llama.cpp.

## Multi-tile extension

PROJ-07 compares one, two and four physically instantiated copies of the same dense engine, each on an independent 128-bit port. Split each output vector group into contiguous balanced row shards and place one padded activation copy before each shard. Broadcast start to all lanes, collect every row tagged with a global index, and complete only when the final lane has finished. Measure no-source-stall behavior and an independent reproducible stall sequence per lane. Check aggregate/per-port bytes, exact fixed-point values for every result, simultaneous output commits, disjoint ranges and group latency. The group wrapper holds busy high through the completion cycle and drops it on the following edge. Concurrent sinks write to independent logical banks in the testbench. Bank arbitration and shared DDR contention are outside the operator boundary.

## Measured implementation decision

PROJ-01 to PROJ-03 passed in results.json. PROJ-04 to PROJ-06 passed in run.log and formal.log, with protocol temporal induction recorded in induction.log. PROJ-07 passed in parallel-results.json. Prefer four independent engines for minimum operator cycles when the transport can sustain four independent input streams. It used 140 DSP48E2, 11,499 primitive LUT1–LUT6 cells and 9,641 FF in the flattened XCUP Yosys mapping. The one-engine case used 35 DSP48E2, 2,851 LUT cells and 2,411 FF. The four-engine group saved 130,560 clocks on gate/up and 48,960 on QKV for 2,064 additional input bytes in each case. The verified workloads and remaining transport, fixed-point propagation and system timing gaps are documented in README.md.
