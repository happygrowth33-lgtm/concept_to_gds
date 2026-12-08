# Host-side Verilator optimization of the fixed N4 first-layer replay

HOST-1. Recompile only the generated N4 hot translation unit from the frozen AGY r2 archive at clang -O2 in place of its final -O1 flag. Keep every generated C++ input, PCH, slow and runtime object, compile define, linker setting and first-layer harness constant. Only a work copy of the archive can change. Preserve clock edges, every evaluation and timing observation.

HOST-2. Run the complete first layer of the first real prompt position at 125 MHz, 192/96 ns DDR and unchanged striping. Require all 32 address/strobe/byte-correct native-derived writes (53,664 bytes), 33 retirements, exactly 221,459 cycles, identical quartet activation and byte-identical archived AXI/logical/write/full-event/FFN files for every replay. Reject a changed cycle or trace. Test coverage ends at this layer.

HOST-3. Alternate original and optimized runs three times each. Report median process CPU, elapsed wall, hardware instructions and cycles from macOS time -l, individual runs, compile time, peak memory, and compile-cost break-even. One worker, low priority, independent absolute build. Host sharing makes wall time variable. No live-job policy, fixture or process changes.

HOST-4. Derive compiler choices from actual commands and a single 1 s sample of the unrelated scalar heldout. A sample is a snapshot of that model and says nothing about speed of a full future request. Account for available trace/probe evidence independently.
