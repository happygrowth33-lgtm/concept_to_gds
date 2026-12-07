# KHH2 and projection unit sharing the four KV260 memory ports

K4-1. Preserve the known-good 200 MHz KHH2 four-reader head implementation from 48451ded003bbdc7add0c57da73cc4fc79a352b5 (hp-bench ID 0x4b484832). Keep all four independently checked score shards at their original MMIO offsets in the 4 KiB map at 0xa0020000. Head DMA addresses are in low DDR and the end-exclusive aperture is 0x80000000.

K4-2. The first executable combination adds a single 125 MHz body reader/writer (PRG1 or a qualified successor). Control is the existing 512 KiB aperture at 0xa0100000. The body shares HP2 with KHH2. SmartConnect must independently route every AR/R and AW/W/B request at the correct clock for each requester, including during backpressure. The top-level manager schedules head and body commands in sequence after checked DONE/drain. The interconnect must retain its own outstanding response attribution under concurrent traffic. No manually switched asynchronous AXI wires are permitted.

K4-3. Bind all HP0–HP3 at 128 bits. Port HP2 alone accepts body writes, enabled with AFIFM4_WRCTRL at 128 bits. Bind AFIFM2..5_RDCTRL at 128 bits. Keep four measurements separate (head-only, shared with 1 body reader, true striping across additional body ports, and full-model physical throughput). Do not describe the single body port as four body readers.

K4-4. Compare exact outputs and port/byte counters in simulation for each pinned engine, validate BD signal, pin clocks/resets and address maps, then check all routed nets, setup/hold for both domains and inter-clock paths, DRC and package hashes. Verify AFI binding, tiny differentiated data on all head HPs, packed output correctness including body DDR writes, and runtime outputs on the board before a physical throughput claim. Board work is recorded separately.

The reset is active-low per clock domain with the original Clocking Wizard 200 and 125 MHz clocks and original synchronizers. Builds have a dedicated directory and a new firmware name, kv260-head4-projection.
