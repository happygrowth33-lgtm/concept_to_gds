# INT8 matrix-multiply tile

This tile computes a 4 × 4 block of a quantized matrix product. Software packs
four values from a column of A and four values from a row of B into each input
beat. It submits K beats per tile and reads four result rows. A host can tile
larger matrices and zero-pad boundary tiles.

| ID | Contract |
| --- | --- |
| GEMM-1 | The interface uses one rising-edge clock. An input beat transfers on `in_valid && in_ready`; an output beat transfers on `out_valid && out_ready`. `in_last` marks the final input beat. Lane zero occupies the least-significant bits. |
| GEMM-2 | For each output element, sum the K signed INT8 products `A[row,k] * B[k,col]` modulo 2³². K is at least one. The result is emitted as four consecutive row transfers in row order, with four signed INT32 lanes per row and `out_last` only on row three. |
| GEMM-3 | Once an output becomes valid, valid, data, and last remain stable until transfer or reset. Input and output handshakes never overlap while draining a tile. |
| GEMM-4 | Active-high synchronous reset aborts partial input and pending output. Ready and valid are masked while reset is asserted. The first accepted beat after reset starts a new tile. |
| GEMM-5 | The nominal clock period is 10 ns. With the source continuously supplying data and the sink always ready, accept one input beat per cycle and return four output rows starting the cycle after the final input beat. A single isolated transaction takes K + 4 cycles under those conditions. |

## Baseline architecture

Sixteen lanes compute the outer product each accepted cycle and accumulate
locally. Input bandwidth is 64 bits per cycle. Output drains one 128-bit row
per cycle. Peak compute-phase rate is 16 MACs per cycle or 1.6 GMAC/s at
100 MHz. The control phase accepts K beats and drains four rows. The test
reports measured cycles for K = 1, 4, 16 and 64, separately from randomized
stress workloads. The four isolated transactions take 101 cycles in total.

The tile is a tensor datapath for an NPU. SRAM, DMA, AXI, command scheduling,
requantization, activation functions, and a host runtime are outside this
tile's interface.

## Verification

- GEMM-1 and GEMM-2 are exercised using a matrix-level dot-product model and
  directed inputs for lane ordering, signed extrema and accumulator overflow.
- GEMM-3 is checked with seeded stalls in simulation and inductive interface
  properties under arbitrary input and sink signals.
- GEMM-4 is exercised by resets during partial accumulation and output drain.
  Formal properties check interface masking and output framing after reset.
- GEMM-5 is checked on the four no-stall benchmark workloads and by
  post-route setup and hold checks.

Output stability, pending-output state and reset masking are inductive.
The row-index framing assertion is checked to 12 cycles, and all emitted
rows are checked against the software model in simulation. The campaign
compares candidates at a fixed 300 × 300 µm floorplan and uses the area and
estimated-power limits in `targets.json`.
The gate-level benchmark repeats the four isolated workloads on the final
Nangate45 mapped netlist using functional cell models. It checks observable
behavior after reset and uses static timing analysis for path delays.
