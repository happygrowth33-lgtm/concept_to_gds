# Independent R25 write-coalescer v2 review

The standalone prototype removes the v1 AW/W dependency and preserves byte strobes through independent channel stalls. The current HP0 local engines serialize writes on individual responses. Exploiting coalescing there would require changing how those engines acknowledge writes, report faults and hand the port to the next descriptor. This review qualifies the standalone behavior only.

| Check | Independent result |
| --- | --- |
| Producer simulation matrix | All 15 v2 results matched the archived result counters. Five subordinate policies × three seeds, 98,798 accepted writes and W beats, 13,617 bursts, 4,644 bursts with W before AW, 15 BRESP errors observed as injected, zero page crossings, zero final byte or frame mismatches, zero stalls reaching the watchdog. The v1 control reproduced both hangs, in modes 1 and 4. |
| Formal safety | Depth-4 base case and temporal induction both passed on exact v2 RTL, full 128-bit datapath and 16 strobes. The checker tracks an arbitrary byte lane of an arbitrary aligned address. |
| Independent Icarus traffic | A separate 8 KiB byte shadow matched after 25 writes in six bursts. Three bursts took W first, two AW first and one AW and W together. The test then checked conflict drain and a restart after coordinated reset. |
| Mutation sensitivity | All eight byte-copied producer mutants failed an independent traffic assertion. Producer formal results remain seven base-case failures and one depth-4 UNKNOWN. A new depth-8 bounded run reaches a step-6 failed-B assertion on the original UNKNOWN mutant. The solver log and VCD are in `receipts/`. |
| Matched XCUP mapping | Yosys 0.64 `synth_xilinx -family xcup` maps v1 → v2 to 115 → 109 LUT1–LUT6, 49 → 50 FDRE, and 10 → 11 RAM32M16. Both use 24 CARRY4 and zero BRAM. The raw logic LUT reduction is six, with one extra distributed RAM primitive and one extra FF. |

## Source and measured scope

The independent copy of `gemma_write_coalescer2.v` hashes to `82983e62fec6703821a8146b21f0286c1237502fe53e2675acacbe6da72edb5d`. The v1 control hashes to `58230d4bdb59d4607476cdc8dae6f812c844143e8d0bf75a34b6bec98a8700a0`. The producer snapshot is identified by its manifest hash in `source-binding.json`; the exposed v2 artifact has a content identity independent of a Git commit. Both upstream proof and cover job input directories contained the same v2 RTL, property file and top as the snapshot. Both mapping runs used the native Verilog reader and identical synthesis options. The entire v2 mapped cell dictionary matched the archived report. The comparison includes no placement, route, integrated resource estimate or hardware performance measurement.

Upstream cover evidence records steps 6 (AW before any W), 9 (three-beat transfer with AW still pending before entry to B) and 36 (completed 16-beat burst). The step-9 predicate permits AW and the final W to coincide. Independent mode 4 waits until after WLAST before allowing AW, and the directed test checks actual channel order at each handshake. This audit reran induction and used the archived cover results.

The proof assumes initial reset and a subordinate that asserts BVALID only after AW and WLAST. Its byte shadow updates on W, even for a later failing BRESP. On reset the checker explicitly copies the accepted-write shadow into its modeled subordinate byte and clears outstanding handshakes. This models a fresh interface epoch. It does not prove preservation of buffered writes across reset or correct handling of stale responses after a unilateral reset. Arbitrarily long subordinate stalls are allowed and eventual completion requires external progress.

## Independent traffic details

- The page-end sequence at 0x0fd0, 0x0fe0 and 0x0ff0 uses distinct masks including zero. The surrounding bytes retain their sentinel values, the zero-strobe beat counts toward AWLEN/WLAST and the pending 0x1000 write starts a new burst. Another 16-beat run probes both touched 256-byte lines and updates each of the 16 byte lanes individually.
- The independent checker compares AW, WDATA, WSTRB and WLAST every cycle that the respective valid is high, including while stalled. It delays B for up to 17 clocks, checks BREADY and ownership through completion, and applies the actual strobes to memory even on an erroring burst. The sticky fault wins when a failed B and error_clear coincide, then persists until explicit clear.
- Drain has lower priority than a new append in FILL. A drain handshake test accepts the concurrent append and checks both beats. A lone write stayed buffered for all 48 observed clocks after the producer stopped. Asserting drain for an aliasing read issued the singleton, blocked the read through 13 clocks of B delay, and exposed the updated bytes afterward. The module has a drain input. It has no read-cache invalidation or discard-flush port.
- A coordinated reset after WLAST and before AW drops the buffered run. The test resets the modeled subordinate's transaction tracking with the manager, then completes a fresh write. Pending data need a completed drain before a lossless reset. Unaligned input stays unaccepted. The surrounding transport must preserve its existing unaligned-fault behavior.

## Compatibility with the resident candidate

At `692b0fa99a6774530a119c5d3be207e87f4090b2`, `gemma_tensor_axi.sv` independently handshakes singleton AW and W, reports `rsp_error` from B, invalidates a matching cache line on local write acceptance, and uses full strobes, 16-byte size and INCR. `gemma_tensor_move.sv` waits in WRITE_WAIT after acceptance; `gemma_vector_endpoint.sv` waits in WRITE_ACK; `gemma_move_endpoint.sv` holds the response owner until reply. `gemma_decoder_system.sv` flushes read-line state at retirement and route changes. The KV260 top multiplexes HP0 with the head and steers B by active owner.

With these masters a single buffered write supplies neither a local B-derived reply nor the next write needed to trigger coalescing. Draining on every write preserves the old handshake at singleton granularity. A future posting adapter would need to preserve per-descriptor fault attribution and byte accounting, stop ingress at fences, drain on a conflicting read, invalidate cached lines on local writes, and keep the HP0 owner and descriptor live through the last B before retirement, reset or handoff. The adapter must supply the fixed AWSIZE and AWBURST fields (and ID where applicable), full local strobes, and the current explicit unaligned error reply. No such adapter or resident qualification is included.

## Replay

The package contains unchanged project RTL, imported evidence and new test sources. The SHA manifest covers all released files. No external license grant has been added. Python, Icarus Verilog 12, Yosys, SymbiYosys, yosys-smtbmc and Z3 are required for the complete replay. On the audited host, /usr/bin/python3 supplies the dependencies of the installed sby script. Each invocation creates a fresh temporary source copy and writes receipts to the supplied directory.

```sh
shasum -a 256 -c SHA256SUMS
out=$(mktemp -d)
python3 reproduce.py simulate "$out"
python3 reproduce.py directed "$out"
python3 reproduce.py formal "$out"
python3 reproduce.py b_failure "$out"
python3 reproduce.py area "$out"
```

Simulation results, source hashes, proof verdicts and primitive counts can be compared across matching tool builds. Formal transcripts include wall-clock time. The BMC negative succeeds as a review check only when the mutant returns a reachable failure at the expected property.
