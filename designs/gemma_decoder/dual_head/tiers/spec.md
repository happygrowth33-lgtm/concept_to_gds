# D4e two-tier physical stage

TIER-1. Start from the exact released img03 scalar stage and the R38 two-clock wrapper. Produce fresh, independent stages for 166.667 or 200 MHz head/HP, retaining 125 MHz control. Tier 1 selects legal2, bridge_p2 and pfl_fused_input_fast_r with the original q8 datapath. Tier 2 selects the same three replacements and q8_p2. Each replacement occupies its original module and file position. Keep the existing scalar and original R38 stage generators callable.

TIER-2. Reject a changed source, missing replacement, incompatible production package or unexpected file difference. Record original, patch and selected SHA-256, complete stage manifest, physical top, deck, Tcl and include closure. All candidate cells use the original interface. Head command/completion and HP0 arbitration, reset and CDC rules remain those of R38.

TIER-3. Elaborate the actual physical top offline with its external PS interface stub and the original Vivado fileset/definitions. Confirm reachability of the real head, four lanes, original or replaced dot/unpackers, and FFN bridge. Run native op16/op17 and a representative 4,096-row op14 on the real bounded four-command scheduler, preserving numerical results, transactions and per-port address order; op17 may rephase. Use the R39 166.667 and 200 MHz, 12 GB/s, absolute 192/96 ns responder. Keep large full-vocabulary sweeps out of this qualification.

TIER-4. The exact control is the released single-clock img03 scalar datapath and its frozen stage. Use original R38 sources for a matched dual-clock reference. Tier 2 is a contingency if a routed 200 MHz Tier 1 build misses its 5.000 ns head setup target and timing identifies an original q8 cone as limiting. Review startpoint, endpoint and logic/routing delay together. Independent global/head setup, hold, CDC, exception coverage and skew gates apply to both tiers. Software elaboration and replay only qualify the build inputs. Physical timing, image and board equivalence remain pending.

## Stage and replay

The scalar control is img03 RTL `692b0fa99a6774530a119c5d3be207e87f4090b2` at 125 MHz, with four HP lanes and HP0 read-lines enabled. Its source archive SHA-256 is `0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec` and its extracted `SHA256SUMS` digest is `2fe058cf996587e5dedb6f059fa1a9baf79c22433a06452720376e83d0150dac`. The Git-only scalar freeze command at physical packaging commit `cb952992c6248db7253c5cc91efaf6c4eefbde1d` is `python3 designs/gemma_decoder/fpga/kv260/freeze.py "$SCALAR"` in a clean checkout of that commit. The clock-wrapper baseline is R38 `f66fbab2b4fba518ff09f78f6bae5e39cce58485`. The timing harness comes from R39 `8f8311a26e80aabe0f838dc0fb0f4889e81bea3e`. The exact input pins cover each of Claude's four author files, each replacement under its production module name, and the original module. [Input hashes](inputs.json)

Use Python 3.11 or later, BSD or GNU patch, Tcl, Icarus Verilog and Verilator. Set `SCALAR` to the extracted frozen img03 stage and `RUN` to a fresh absolute build path. For the numeric replay supply the R39 pinned `PROJ`, `FIXTURES` and `HEAD_WEIGHTS` paths. Native files and raw witnesses stay in the external build directory.

```bash
set -e
T=designs/gemma_decoder/dual_head/tiers
mkdir "$RUN"
for freq in 166.667 200; do
  for tier in tier1 tier2; do
    python3 "$T/stage_tier.py" "$SCALAR" "$RUN/$tier-$freq" "$freq" "$tier"
    python3 "$T/hierarchy.py" "$RUN/$tier-$freq" "$RUN/hier-$tier-$freq"
  done
done
for freq in 166.667 200; do
  python3 "$T/../stage.py" "$SCALAR" "$RUN/original-$freq" "$freq"
  for tier in original tier1 tier2; do
    python3 "$T/replay.py" "$RUN/$tier-$freq" "$RUN/replay-$tier-$freq" "$PROJ" "$FIXTURES" "$HEAD_WEIGHTS"
  done
done
python3 "$T/negative.py" "$SCALAR" "$RUN/tier1-200" "$RUN/hier-tier1-200/top.vvp" "$RUN"
python3 "$T/check_release.py" "$RUN"
```

Each fresh stage contains the physical owner's standalone `build.sh KV260_BOARD_REPO NEW_OUTPUT`. It checks the entire stage manifest before invoking the tool. The 546-command production ROM stays in the physical stage. The native simulation replaces the ROM with four scheduler commands and limits the instantiated vocabulary to 4,096 rows. It reads the selected RTL from that physical stage and extracts the head and HP mux from the same staged production decoder wrapper. The hierarchy check separately elaborates the complete production top, including the full-vocabulary parameter and its four real lanes, with an external PS port fixture.

The qualification compares each port's accepted AR and AW address and burst length in order, all five AXI handshake counts, every accepted W beat (16 data bytes, WSTRB and WLAST), and strobed native result bytes. R data is supplied by the same deterministic native memory image and an in-order responder. Cross-port cycle alignment can vary with pipeline depth. The full-valued W data and exact command records stay in the local witnesses. [R39 measurement contract](../tb/absolute-spec.md)
