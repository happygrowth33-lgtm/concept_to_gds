# R25 independent transport and CDC audit

The HP0 read-line RTL matches the resident candidate `692b0fa99a6774530a119c5d3be207e87f4090b2` byte for byte. The write coalescer and head clock-domain bridge are separate prototypes. Only the HP0 transport has a source binding to this candidate. The following results cover standalone logic. Board traffic, routing, frequency, power and throughput require separate evidence.

| Source | Archived formal result | Independent replay from package |
| --- | --- | --- |
| HP0 read-line transport, `READ_LINES=1` | Full 128-bit base case and temporal induction passed at depth 4. Five 4-bit reachability covers completed by step 39. | Both benches pass the original. Frozen R19 traffic detects 8/11 mutated RTLs. R19 traffic plus three directed transactions detects 11/11. |
| HP0 write coalescer | Full 128-bit base case and temporal induction passed at depth 4. Three reachability covers at steps 4, 11 and 37 include a full 16-beat burst. | Ordered data, page boundary, line hazard, drain and sticky BRESP checked. AW/W dependency stalls a pending burst for all 64 observed cycles. |
| Head clock-domain bridge | Multiclock base case and temporal induction passed at depth 6. A step-27 cover witnesses two complete round trips. At depth 34, six of seven mutated designs fail bounded safety. `ready_ignores_ack` passes that bound. | Three command/retire round trips at each of two clock ratios, with held payload and coordinated reset during a command. |

## HP0 transport

The local interface uses single-outstanding ready/valid requests with a 32-bit byte address and 128-bit word, plus ready/valid data/error replies. The AXI interface issues 16-byte singles or aligned 16-beat read bursts and singleton writes. `line_allowed` and `line_flush` are caller inputs. The formal DUT differs from the frozen RTL only by a verification include before `endmodule`. `audit-report.json` records the Git path and SHA-256 of the frozen file, the actual solver input copies, resolved configurations, engine logs and cover traces.

The proof tracks an arbitrary aligned word and assumes initial reset. A successful, in-frame read beat of that word must contain the modeled memory value. A W handshake changes the modeled value even when a later BRESP reports failure. A foreign writer may change it only on `line_flush`. The successful-response equality excludes a flush after request acceptance and before reply. The implementation proof covers single-request ordering, stall stability, alignment and 4 KiB containment, unique tags, data coherence and error/invalid-fill handling under these assumptions. Scheduler authorization of the entire fill region, external-writer invalidation and eventual delivery under stalls are outside that proof.

The five narrow-data witnesses reach a rejected fill (3), a successful fill reply (20), write invalidation (22), a tracked-word hit (22), and both tags valid (39). A separate four-bit BMC requested 60 steps. Its last log entries start assertion checks at step 37 and assumption checks at step 38. This interrupted run has no terminal pass.

The original formal mutation jobs report reachable failures for `no_flush_clear` and `unaligned_line_base`. The other nine return UNKNOWN after failed induction. The independent Icarus benches exercise the exact saved mutation files. The frozen R19 bench alone misses `ignore_flush_on_hit`, `no_victim_clear` and `single_rresp`. The added transactions check simultaneous flush and cached request, failed replacement of a valid victim, and error propagation on a singleton read. The combined suite produces a concrete assertion failure for every mutant, including all nine UNKNOWNs. `wrong_line_index` returns a known unequal 128-bit word. The individual SHA-256, simulator exit codes and first failing observations appear in `audit/independent-mutants.json`. These are distinct from the original formal outcomes.

## Write coalescer

The source accepts full, 16-byte-aligned writes at a 32-bit address, holds up to 16 consecutive 128-bit words within a 4 KiB page and issues one AW/W/B transaction at a time. Unaligned writes cannot handshake. `probe_tag[23:0]` identifies a 256-byte read line, `probe_block` indicates a conflict, `drain` requests issue, `empty` reports completion and `error` latches BRESP faults until `error_clear`. An adapter would need to supply the fixed AXI sidebands, including full byte strobes, 16-byte size, INCR and fixed ID, drain a partial run on a conflicting read, wait for B before descriptor retirement, and attribute a late write fault to its issuing descriptor. The formal harness models memory changes on W and assumes BVALID only after the final W.

The source waits for AWREADY before asserting WVALID. With `AWREADY = WVALID` and `WREADY = 1`, the directed test observes a stable `AWVALID=1, WVALID=0` for 64 consecutive clocks. The state transitions keep that transaction stalled for as long as the subordinate uses that policy. Raising AWREADY separately lets the test verify both data beats and the response. Independent AW/W progress needs a design change before general AXI integration. The source uses the Verilog-2005 identifier `extends`. The Icarus harness compiles the original in that language mode.

## Dual-clock head

The bridge transfers a 242-bit command and a 125-bit retirement over ready/valid interfaces and permits one outstanding command. Four control toggles cross through two-stage `ASYNC_REG` synchronizers. Each wide payload crosses as a held bus. The formal clocks have unconstrained edges, including simultaneous edges. Both resets are held inactive throughout the proof and the state starts with RTL initial values. The head may retire only a command it has taken, once. Under these assumptions the safety proof establishes bounded occupancy, ordering, stable held values and receiver data equality. Eventual progress needs both clocks and cooperating endpoints. The digital model does not represent metastability.

The RTL specifies paired reset for at least three cycles in each domain. Independent tests use half-periods 4/3 and 3/5 and assert both resets together. Reset interruption with independent domain resets remains unqualified. The upstream 31-file manifest and Yosys head-only stat identify `gemma_resident_head`. Neither includes the bridge. There is no bridge-integrated post-route timing or 125/200 MHz qualification in these assets.

Before selecting a split clock for hardware, establish the actual generated-clock relationship and reset sequence. For asynchronous clocks, constrain the held-data datapaths so every bit settles before destination capture. Check delay and skew against the true handshake window after routing. Check exception precedence because a blanket asynchronous clock group can override a targeted maximum delay. Verify synchronizer placement, CDC structure, bus skew and setup/hold in both domains, and report post-route synchronizer MTBF using realistic clock and toggle rates. [AMD asynchronous signal constraints](https://docs.amd.com/r/2026.1-English/ug903-vivado-using-constraints/Constraining-Asynchronous-Signals) and [AMD synchronizer MTBF reporting](https://docs.amd.com/r/en-US/ug835-vivado-tcl-commands/report_synchronizer_mtbf).

## Provenance and repeatability

`assets/` holds byte copies of the releasable RTL, harnesses, mutation sources, scripts and standalone Yosys statistics. `jobs/` holds resolved proof/cover configurations and engine logs. The upstream top-level checksums omitted all three primary RTL files. `audit-report.json` binds the observed source trees, outputs and available mutation records by hash. Original per-mutant run directories were removed by the producer scripts. The audit verified the available source and console records. Fully bound input snapshots exist for the main solver jobs. Long solver and synthesis jobs were not rerun in this audit.

Imported standalone mapping statistics sum LUT1–LUT6 cells. The transport reports 157 LUTs and 329 FFs with the cache disabled, or 279 LUTs, 394 FFs and two RAMB36E2s enabled. The write prototype reports 115 LUTs, 49 FFs and ten additional RAM32M16 cells. The available HP0/coalescer mapping reports lack an input digest or complete synthesis script. Use these numbers only within their stated standalone scope.

From the package root, verify hashes and replay independent checks with Python 3 and Icarus Verilog 12.0. These commands write results to a temporary directory. The archived receipts were reproduced byte for byte from the packaged sources.

```sh
shasum -a 256 -c SHA256SUMS
out=$(mktemp -d)
python3 audit/replay_mutants.py assets/hp0-transport "$out/mutants.json"
cmp audit/independent-mutants.json "$out/mutants.json"
python3 audit/run_standalone.py assets "$out/standalone.json"
cmp audit/standalone-tests.json "$out/standalone.json"
```

To reproduce a main formal job, use its original `.sby` file in the corresponding `assets/` subdirectory with SymbiYosys, Yosys, yosys-smtbmc and Z3 and select `prove` or `cover`. For example, run `sby -d /tmp/r25-readline-proof readline.sby prove` from `assets/hp0-transport/formal` with an unused output directory. The preserved `jobs/` logs distinguish recorded proof evidence from the simulations performed for this audit.
