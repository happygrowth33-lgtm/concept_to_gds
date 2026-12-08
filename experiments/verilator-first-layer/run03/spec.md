# Host compiler diagnostic on queued run03 image sources

RUN-1. Preserve the original run03 scalar and Tier1 model, clocking, generated inputs, and original qualification binaries. Test an isolated host O2→O1 recompilation of precisely one hot generated TU. Start with scalar, continue to Tier1 only on a measured gain. Run with one low-priority worker and sample physical-guest headroom.

RUN-2. Issue the original descriptors PC0–32 for short prompt position zero. The diagnostic deck replaces only PC33 with an exact copy of PC545, which scans 262,144 real LM head weights and consumes the quantized PC29 output at the actual scratch address. This is a first-layer FFN-input activation, a real native query that differs from the normal final-layer LM activation. Independently recompute and check all native row scores, each row ID, full argmax with primary-ID tie policy, DDR result and 32 preceding native outputs.

RUN-3. Confirm byte-, address-, strobe-, status-, port- and edge-exact AXI handshakes with a streaming SHA-256 over all five channels; compare the original and candidate on the same architecture, command sequence, bytes and end clocks. Separately report measured host CPU and wall for body and full scan, compile cost and reproducibility. No full-request ordering or execution change.
