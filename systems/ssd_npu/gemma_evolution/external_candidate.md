# Evaluating an FPGA and runtime change together

Start a separate campaign from a measured champion commit. The CPU pilot already records lineage, alternates measurements on one board, checks exact output against an independent oracle, and promotes through E3–E5. The Q8 projection experiment also supplies a working loader, reference-row comparison and hardware completion counters. Its measured slowdown remains evidence about that GPIO implementation.

The proposed adapter accepts one parent manifest and one candidate manifest. Each binds the Git commit, RTL top, runtime library and driver hashes, bitstream and overlay hashes, register ABI, Vivado part and version, timing and route reports, clock constraints and programmed frequencies. Record the board revision, OS and boot image, actual loaded overlay identity, runtime-selected backend and board clock readback with each trial. Keep the benchmark client identical across arms. Give each arm its own backend library under the same client ABI. Version this extension to E2 separately from the CPU pilot.

A single board owner acquires the lock and loads each arm in the prescribed round and prompt order. Verify image identity and reset state after reconfiguration. Restore the prior image on exit. Qualify a real inference operator against the CPU reference, then require hardware completion counts consistent with the dispatched work and consume its returned result during timed inference. Record warm-up operations separately. Archive programming time independently.

Use the pinned Q8_0 checkpoint, four decode threads, two fixed prompts, 16 output tokens and existing prompt-to-final-byte timer. Replay the frozen third prompt on both arms for correctness. Compare prompt IDs, output IDs and bytes. Across three paired rounds, require every speed ratio above 1.00 and the median at least 1.03.

Implement manifest validation, per-arm deployment and evidence ingestion before admitting cross-module commits. Report proposals attempted, oracle passes and promotions separately. Establish cumulative gain by remeasuring the final champion against Genesis in a fresh paired trial.
