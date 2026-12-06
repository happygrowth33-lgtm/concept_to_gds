# KV260 read-only AXI Q8 block probe

One AXI4-Lite command causes a single 64-byte AXI4 INCR burst on a read-only master. The 64 bytes comprise two packed signed INT8 vectors X[32] then Y[32]. Result is the exact scalar sum of 32 signed X[i] × Y[i]. This probe tests the transaction boundary for an eventual tiled Gemma projection. It omits Q8_0 block scales, multi-row tiling and writes to DDR.

| ID | Required behavior |
|---|---|
| BR-1 | One rising-edge clock, active-low synchronous reset. AXI4-Lite 32-bit data, 6-bit byte address. Accept AW and W in either order; hold B/R response stable until READY. Only full-word strobes for writes. |
| BR-2 | Byte offset 0x00 is start (write 1) and status (read: bit0 busy, bit1 done, bit2 fault). 0x04 is a read/write 32-bit DMA base, 0x08 the signed result and 0x0c successful packed-block count modulo 2^32. A base must be 64-byte aligned and fall in the PS DDR_LOW aperture 0x00000000–0x7fffffff; the last permitted starting address is 0x7fffffc0. Base writes stage the full address, with validation on start. Software uses a DMA-mapped contiguous buffer accessible by the PL. No HW cache coherency is assumed. |
| BR-3 | On valid start clear previous result/done/fault, raise busy, issue one 64-bit AXI4 read burst ARLEN=7, ARSIZE=3, ARBURST=INCR. Target 32-bit byte addresses. An aligned burst cannot cross a 4 KiB page. A misaligned start, start/base change while busy, unsupported address or partial write returns SLVERR and must not issue/modify the running command. Idle software can reuse a completed descriptor. |
| BR-4 | Hold AR payload stable while stalled, consume only RVALID && RREADY. Correct RLAST is on beat eight. Fault any non-OKAY RRESP or misplaced RLAST; drain until RLAST on a late termination and publish zero on error. Hold done/result until start/reset. On success clear busy, set done, increment hardware counter and expose correct signed INT32. |
| BR-5 | Offline acceptance includes signed extrema, deterministic random vectors and response stalls; independently check the burst signals, ordering, result, counter, error and repeated-command semantics. Compare single fixed burst against the measured GPIO candidate's 21 software-visible transfers per block. Hardware latency, board accuracy and model throughput require physical validation. |

The unit is a single-command bring-up stage. Fixed 64-byte alignment and layout keep page-splitting and a general gather engine out of this experiment. Production would need a packed-weight layout or a DMA scatter/gather contract, DDR allocator/cache synchronization and PL DDR access through PS S_AXI_HP0_FPD.

## Reproduce

Run `make DESIGN=kv260_q8_burst PLATFORM=kv260 BUILD="$PWD/build/burst-run" check` with Python 3, Icarus, Verilator and Yosys. This runs functional simulation, a 12-cycle bounded protocol proof and standalone UltraScale+ synthesis. The proof explores arbitrary address/control handshakes and stalls, constraining the data channel payload to zero; independent scalar vectors check arithmetic. The reset test assumes master and subordinate share reset and drop an outstanding transaction.

For the block design, run `vivado -mode batch -source designs/kv260_q8_burst/fpga/kv260_bd.tcl -tclargs /path/to/kv260-board-definition /absolute/fresh/project` with Vivado 2022.2 and K26 support. The command creates and validates the block design. PS M_AXI_HPM0_FPD accesses the four control registers at 0xA0020000. The probe's M_AXI uses a separate SmartConnect to S_AXI_HP0_FPD with a 64-bit data width and access to the 2 GiB DDR_LOW aperture. Linux must allocate/map DMA memory and synchronize CPU caches before handing the buffer to PL.

Applying this to the live model requires returning four A53-ordered partial sums per Q8_0 block and applying each weight/activation scale, or independently qualifying another reduction. The scalar sum in this probe is an integer datapath test. It does not implement the original vector-lane floating-point reduction. Transfer of many adjacent blocks in one command, reuse of an activation vector across rows and coalesced result writeback remain separate design changes. DDR throughput, application token/s and routed timing must be measured on an implemented candidate.

## Results

Simulation passed 69 signed dot products, three read faults and a mid-burst reset. It observed 73 address handshakes, 574 accepted data beats and 842 cycles of address backpressure. Bounded protocol proof, lint and synthesis passed. Standalone logic synthesis estimated eight DSP48E2, 216 FDRE and 420 LUT2–6 for this probe. [Simulation](evidence/sim.log) · [Protocol proof](evidence/formal.txt) · [Synthesis](evidence/synthesis.txt)

Vivado 2022.2 validated the block design with the target board preset, control window, HP0 DDR segment and active-low reset. The control interconnect warned about unsupported WRAP accesses and the read-only DMA interconnect warned about the unused write-channel AWUSER width. The build did not target timing closure or emit a bitstream. [Vivado transcript](evidence/vivado-bd.log) · [Verified inputs](evidence/inputs.sha256)
