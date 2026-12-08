# Whole-request Tier1 comparison

| ID | Test and expectation |
|---|---|
| W1 | Use the byte-exact scalar R2 and Tier1 200 MHz physical source tarballs, the production decoder parameters, all resident arithmetic and all 262144 vocabulary rows. Observe real scheduler handshakes, CSR completion and all four external HP interfaces. |
| W2 | System and control run at 125 MHz in both arms. Tier1 head and HP use a separate 200 MHz clock and the physical command, reset, owner and FIFO crossings. Sample before rising edges. Use a fixed noncoincident phase with 0.5 ns resolution. |
| W3 | Model a shared four-port DDR with work-conserving round-robin allocation across R data production and W data acceptance, one 16-byte reservation per transfer. All channels use absolute earliest 192 ns first R and 96 ns last-W/AW to B, rounded up at the observing HP edge. Simulate the same 12.229 decimal GB/s aggregate cap in both arms. This single calibration point comes from KHH2 head reads; mixed traffic, row conflicts, PS contention and controller turnaround are uncalibrated. |
| W4 | First replay the complete six-input short prompt plus two generated outputs. Compare returned DDR token, MMIO result, feedback input, every descriptor and HP byte ledger, local reads and writes, watched byte windows, all FFN outputs and both independent native and Ollama references. Only then replay short and storage with 16 outputs. |
| W5 | Compare the actual per-position MMIO issue-to-observed-result intervals in 8 ns system cycles, including all operations and polling. Report time to first output, post-first decode and prompt-to-final separately, plus per-op occupied cycles. Exclude boot and model load. These are simulated device intervals. |
| W6 | Wait for successful joined scalar and frozen scalar heldout review. The heldout owner has assigned the next simulation slot. Run each arm serially and retain original results. A failed gate prevents subsequent workload execution. |

The legacy full16 reference used four independent rate-unlimited responders and one clock. It supplies independent semantic and per-descriptor traffic reference traces. New matched scalar results use the shared service cap.
