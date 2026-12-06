# KV260 FFN implementation experiments

The common workload is the Gemma 3 270M Q8_0 feed-forward network. This campaign tests three modifications after the [quantitative FFN roofline review](../kv260_offline_matrix/ffn-roofline-review/README.md). Its parent evidence commit is `01cae86d89773dc4e8f4614d7ce48886f7461828`.

| Experiment | Implementation owner | Controlled comparison | Evidence stage |
|---|---|---|---|
| [Fix 1. Projection timing](fix1/README.md) | Claude | Frozen score/byte contract plus continuous-valid command boundaries. Matched 125 MHz physical harness | Passes command boundary and closes 200 MHz when placed and routed at 5 ns. |
| [Fix 2. Compact packed gearbox](fix2/README.md) | Codex | Same Q8_0 bytes, score oracle, engine counts, stall patterns and completion clocks | Rev 1 fails continuous command boundary. [Guarded rev 2](fix2/guarded/README.md) verified in simulation and logic mapping. Both revisions meet the ~175 MHz timing point on their own routed implementations. |
| Fix 3. Prefill weight reuse | Antigravity | Several prompt positions per weight tile; compare exact outputs and actual transfers | [Source, peer verification and Yosys mapping](fix3/README.md) published. B8/L4 routed at 125 MHz and meets the ~150 MHz timing sweep point. |

Each provider owns a different engineering hypothesis. Differences across the three runs combine task and implementation choices, so these measurements support candidate decisions. A comparison of the models themselves would require each provider to solve the same assignment on matched budgets.

Fix 1 reproduced 45,064 oracle and baseline row results with equal accepted bytes across 22 replay cases. Four-engine gate/up cycles were unchanged. A continuously valid source exposed one excess accepted beat on the baseline command boundary; the candidate passed all four directed modes. The zero-row command gained one cycle, and one stalled QKV replay finished two cycles earlier. In the separate four-engine Yosys map, Fix 1 used **8,408 LUTs and 11,741 FFs** against 11,499 LUTs and 9,641 FFs on the baseline. [Command-boundary observation, scope and timing hypothesis](fix1/README.md).

The fixed gearbox completed the simulated replay in exactly the same cycles as the baseline. Twelve full jobs checked 33,792 values, with 38 additional directed command checks. Under identical Yosys pre-placement mapping, four engines used **11,499 → 9,606 LUTs** and **9,641 → 9,201 FFs**, with 140 DSPs in both. These LUT counts come from generic primitive mapping and have a separate measurement boundary from the subsequent Vivado reports. [Replay, proof depth and mapped resources](fix2/README.md).

The continuous-valid test later found that Fix 2 revision 1 accepted one extra beat at a descriptor boundary, as did the baseline. **Guarded Fix 2 revision 2** passed all four 40-command modes, preserved all 33,792 checked outputs and the bounded-source cycle counts. Adding the guard cost 84 mapped LUTs (9,606 → 9,690), with unchanged FF/DSP counts. The guarded revision separately met 125 MHz with +2.623 ns setup and +0.010 ns hold. Its placement also passed at ~175 MHz (+0.337 ns setup), while the 200 MHz constraint produced −0.377 ns. It used 16,762 LUTs, 8,958 FFs and 8 DSPs in Vivado. [Directed regression, sources and proof scope](fix2/guarded/README.md).

For eight real prompt positions with continuous source data, repeated scalar gate/up passes used **1,393,072 cycles and 22,287,744 input bytes**. Fix 3 consumed **2,790,784 bytes**. A single compute lane completed in **655,766 cycles** (2.12×), and four lanes completed in **174,483 cycles** (7.98×). Moving from four to eight lanes yielded 20 more cycles of savings on the single input port. Batch one showed no speedup. The provider also ran the 28-position storage prompt as three batches of eight plus four and reported a 6.99× cycle speedup at four lanes. [Weight reuse assumptions, resource tradeoffs and independent row checks](fix3/README.md).

A separate Claude fallback pipelined the product/sign path after reviewing Fix 1’s post-route critical path. It matched 45,064 reference outputs and added two command cycles when a command contains rows. Its timing needs a route tied to its own RTL hashes. The primary Fix 1 closed 200 MHz with the earlier RTL, so the optional pipeline was unnecessary for that result. [Optional pipeline variant and tests](fix1/pipeline200/README.md).

**Timing at 200 MHz.** On the 125 MHz implementation of Fix 1, raising the clock constraint to 200 MHz produced −0.273 ns setup slack. A fresh implementation of the **same RTL** under the 5 ns constraint achieved **+0.380 ns setup, +0.010 ns hold and +1.738 ns pulse-width slack**. The kernel used 14,935 LUTs, 11,540 FFs and 8 DSPs. This qualifies the registered operator in its FPGA harness. Full-chip memory timing and application performance await integration. [Actual 5 ns implementation](physical/ffn-bist-fix1-200/summary.json) · [Frozen candidate selection](physical/choice-200.json).

The single-input-port B8/L4 implementation of Fix 3 reached **+2.010 ns setup / +0.010 ns hold at the 125 MHz build target**. Its operator occupied **13,530 LUTs, 5,958 FFs, 20 RAMB36 tiles and 8 DSPs** in Vivado. Retiming the same placement passed approximately 150 MHz and failed 175 and 200 MHz. This route validates the standalone operator’s clock and area. The CPU time it would replace and the integrated memory overhead remain unmeasured. [Prefill route and source](physical/ffn-bist-fix3b8l4-125/summary.json).

## Independent comparison and product interpretation

The independent assessor replayed the baseline, Fix 1, two Fix 2 revisions and a combined implementation using the same real model rows. The four-engine combo delivered the same exact results in **43,573 cycles** with continuous source data and **58,432 cycles** with seeded stalls, one cycle below the original in each case. It passed all four continuous-valid command modes. The separately frozen Fix 3 handles prefill: eight positions × 4,096 outputs were checked against an integer oracle. The four-token-lane version used **174,483 ideal-source cycles**, with **174,080 weight beats** for the eight positions. [Five-way scalar and batched prefill comparisons](integration/README.md).

For the earlier physical Gemma workload, a 3% end-to-end rate improvement requires shortening the median two-request round by roughly **81.88 ms**. At 200 MHz, a hypothetical four-token-lane schedule of five commands requires 4.361 ms. At 125 MHz it requires 6.977 ms. At 200 MHz, at least **86.241 ms** of CPU layer-0 gate/up service would need to be removed across both prompts, before other exposed costs. The board trace contains no direct measurement of that CPU phase. [Application break-even analysis and derivation](model/application-rate.md).

## Matched Vivado measurements

The clock-only registered harness includes a self-driven source and capture logic. “Pass” below requires setup, hold and pulse-width closure across the wrapper, zero routing errors and zero unconstrained internal endpoints. The timing sweep applies new constraints on the same routed image. Resources below belong to the operator alone. A change in boundary, implementation clock or routing directive can change the resulting paths and slack.

| Candidate | Implementation target (MHz) | Highest tested passing clock (MHz) | Setup / hold at target, ns (whole wrapper) | Operator LUT / FF / DSP | Routed nets | Job seconds |
|---|---:|---:|---:|---:|---:|---:|
| [ffn-bist-baseline-125](physical/ffn-bist-baseline-125/summary.json) | 125 | 149.99 | +2.138 / +0.010 | 17,181 / 9,364 / 8 | 25,892 | 649.6 |
| [ffn-bist-combo-125](physical/ffn-bist-combo-125/summary.json) | 125 | 149.99 | +2.284 / +0.010 | 16,571 / 10,248 / 8 | 25,992 | 580.2 |
| [ffn-bist-fix1-125](physical/ffn-bist-fix1-125/summary.json) | 125 | 175.01 | +2.727 / +0.009 | 14,915 / 11,540 / 8 | 26,093 | 569.2 |
| [ffn-bist-fix1-200](physical/ffn-bist-fix1-200/summary.json) | 200 | 200.00 | +0.380 / +0.010 | 14,935 / 11,540 / 8 | 26,098 | 495.5 |
| [ffn-bist-fix2-125](physical/ffn-bist-fix2-125/summary.json) | 125 | 175.01 | +2.447 / +0.010 | 17,014 / 9,002 / 8 | 26,815 | 579.7 |
| [ffn-bist-fix2guard-125](physical/ffn-bist-fix2guard-125/summary.json) | 125 | 175.01 | +2.623 / +0.010 | 16,762 / 8,958 / 8 | 26,796 | 470.3 |
| [ffn-bist-fix3b8l4-125](physical/ffn-bist-fix3b8l4-125/summary.json) | 125 | 149.99 | +2.010 / +0.010 | 13,530 / 5,958 / 8 | 21,206 | 436.8 |

The earlier serial-I/O harness had external input hold violations. This table uses a fresh baseline under the same on-chip clock boundary as the candidates. The absolute slack difference from the earlier run includes source-boundary and place/route effects.

## Measurement boundaries

Simulation reports cycles per defined transaction alongside useful MAC, input/weight bytes, engines and stimulus. Model rates based on a chosen clock carry their assumptions. Physical timing is measured separately for the original operator and candidate under the same FPGA part, boundary harness, tool and constraints. A passing route needs nonnegative setup/hold/pulse slack, complete routing and a constraint coverage check. Board energy, full-Gemma delivered tokens/s and actual payment have no readings yet in this campaign.

Each published usage record identifies its provider, assigned workstream, native source, time interval, scope and cost provenance. Engineering token totals count native calls once, including cache reads where applicable. Concurrent tool jobs may overlap provider intervals.

Seven completed FPGA implementation jobs accumulated **3,781.22 runner seconds**. Each job reports its wall duration and local checkpoint digest. Board power and new end-to-end Gemma throughput were outside these experiments.

## Current metering snapshot

Each span runs from task dispatch to the last attributable native response or provider step. It includes tool waits and may overlap the other workers. Missing token fields are excluded from the known lower bound. Actual billed dollars and allocation of each subscription are unknown.

| Workstream | Responses | Known engineering tokens | Observed wall span (s) | Last event (UTC) |
|---|---:|---:|---:|---|
| [fix1-claude](usage/fix1-claude.json) | 21 | 2,584,961 | 641.5 | 2026-12-06T18:09:30.080Z |
| [fix1-fallback-claude](usage/fix1-fallback-claude.json) | 9 | 1,489,045 | 361.9 | 2026-12-06T18:38:03.908Z |
| [fix2-codex](usage/fix2-codex.json) | 56 | 11,161,208 | 1043.6 | 2026-12-06T18:15:32.655Z |
| [fix3-antigravity](usage/fix3-antigravity.json) | 46 | 18,326,899 | 1930.0 | 2026-12-06T18:30:58.939Z |

The three primary implementation assignments account for **32,073,068 known engineering tokens**, including 30,746,217 known cache reads (123 responses). The optional Claude fallback adds 1,489,045 tokens and brings the scoped implementation total to **33,562,113**, including 32,203,513 known cache reads. The Antigravity subtotal excludes an unreported first-response cache-read field. These figures exclude coordinator and independent validation sessions; measured Vivado durations are listed above. The native receipts provide no dollar valuation or actual account charges. [Provider-specific counting rules, time spans and totals](usage/totals.json).

## Reproduction

The [prefill fixture builder and digests](fixtures/README.md) describe the Gemma source, 28-position activation capture, independent numeric oracle and generated outputs. Generate model-derived data locally. Each experiment includes RTL source, build commands, flags, test scope and results for the recorded runs. The baseline references include [layer-0 trace and score hashes](../kv260_offline_matrix/projections/parallel-results.json) and [previous operator timing](../kv260_offline_matrix/physical/khh2-ooc-proj4-registered-01/summary.json).
