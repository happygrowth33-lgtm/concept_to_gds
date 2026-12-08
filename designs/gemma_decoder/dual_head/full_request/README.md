# Scalar R2 and Tier1 whole-decoder replay

The wrapper exposes scheduler and AXI signals from the actual complete native resident decoder. Both arms retain all operators, the 546-entry deck, private model arenas, and the full 262144-row head. The Tier1 arm uses its actual command bridge, reset fence and FIFO crossings. The host-side CSR driver submits all inputs and feeds the previous returned ID into the next command.

```sh
mkdir /Users/brian/Desktop/Project/Concept_To_GDS/build/kv260-gemma-dma-evolve/tier1-whole-request-run03
python3 -B prepare.py tier1
python3 -B prepare.py scalar
python3 -B queue.py
```

Those commands describe the original preparation on the assigned host. The existing output is one-shot. Its `order.json`, `status.json`, `events.jsonl` and per-case `launch.json` distinguish reservation, execution, and verified output. A positive case writes `result.json` after independently checking each command's traffic, return tokens and FFN byte windows. A matched case also requires byte-identical per-descriptor physical write transcripts, including address, byte strobe and all active data bytes. Raw tensors stay in the private build directory.

The rate cap comes from the median of six KHH2 full-vocabulary four-port decode read measurements at 200 MHz. The same bus budget applies to write data in both simulation arms. Arbitration uses fractional credits, eight rotating read/write slots, and independent per-lane AXI queues. A response held under R backpressure occupies one per-port register, so the arbiter charges its DDR beat at production. A write consumes one grant when accepted. The terminal monitor reconciles grants with all R and W handshakes.

For dual clocks, 192 ns and 96 ns first become visible at 195 ns and 100 ns on the 5 ns HP clock. At 125 MHz the first eligible edges are exactly 192 ns and 96 ns. Queueing can increase both. The model omits DDR bank/row timing, actual PS competition and read/write turnaround. KHH2 supplies one aggregate calibration point. MMIO intervals are simulated register transactions with polling every 1024 system cycles, rather than Linux timing. No physical benchmark or token/s projection is implied by staging.


The first waiter stopped before either arm launched because its predecessor failed an obsolete receipt-key check. The owner repaired the predecessor and launched the heldout model under controller 29340. The replacement queue has its own `run03` outputs and uses the unchanged, previously compiled and hashed `run02` binaries. The mandatory heldout disposition is pinned in `evidence/predecessor-recovery.json`.

## Serial short2 checkpoint

Run03 preserves the original heldout validation, two illegal-input controls and six matched cases. After both short2 models retire 3,801 commands and their per-command writes agree, the controller publishes a SHA-bound grant under `n4-interleave/`. It runs N4 short2 synchronously and validates its owner receipt before launching the matched N4RMS short2. Both runners retain their existing binaries, native oracles, scorers and output paths. The four 16-token cases follow. The source, binary and command pins are in `evidence/interleave-pins.json`.

A consumed launch claim or output directory prevents automatic replay. A prelaunch refusal leaves the four long cases eligible and defers only the unconsumed pilot to the original tail. The release watcher validates each original matched pair, waits for controller exit and an idle process table, and gives the dense RMS owner its original marker. A deferred pilot can run at that tail only upon verified dense completion and an idle slot. Persistent controller locks prohibit a second queue owner. Any unexpected controller termination leaves the one-shot artifacts intact for owner review.

The transfer from the initial unlaunched waiter uses `queue.py --resume-idle` at its single initial waiting event. The binary, fixture and oracle checks run again. `interleave-order.json` binds the new controller and `n4-interleave/outcome.json` records actual dispatch or deferral. Run `python3 -B check_interleave.py` for the model-free ordering and exclusivity controls.
