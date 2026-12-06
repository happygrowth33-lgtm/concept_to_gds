# KV260 FFN implementation experiments

The common workload is the Gemma 3 270M Q8_0 feed-forward network. This campaign tests three modifications after the [quantitative FFN roofline review](../kv260_offline_matrix/ffn-roofline-review/README.md). Its parent evidence commit is `01cae86d89773dc4e8f4614d7ce48886f7461828`.

| Experiment | Implementation owner | Controlled comparison | Evidence stage |
|---|---|---|---|
| Fix 1. Projection timing | Claude | Frozen operator and input workload, matched 125 MHz FPGA timing harness | In progress |
| Fix 2. Compact packed gearbox | Codex | Original Q8_0 byte layout, same replay, engines, independent stalls, counters and score outputs | In progress |
| Fix 3. Prefill weight reuse | Antigravity | Several token positions per weight tile, scalar reference for each output and actual transfers counted | In progress |

Each provider owns a different engineering hypothesis. Differences across the three runs combine task and implementation choices, so these measurements support candidate decisions. A comparison of the models themselves would require each provider to solve the same assignment on matched budgets.

## Measurement boundaries

Simulation reports cycles per defined transaction alongside useful MAC, input/weight bytes, engines and stimulus. Model rates based on a chosen clock carry their assumptions. Physical timing is measured separately for the original operator and candidate under the same FPGA part, boundary harness, tool and constraints. A passing route needs nonnegative setup/hold/pulse slack, complete routing and a constraint coverage check. Board energy, full-Gemma delivered tokens/s and actual payment have no readings yet in this campaign.

Each published usage record identifies its provider, assigned workstream, native source, time interval, scope and cost provenance. Engineering token totals count native calls once, including cache reads where applicable. Concurrent tool jobs may overlap provider intervals.

## Reproduction

Validated source, commands, fixture digests and reports will appear with each released candidate. The baseline references include [layer-0 trace and score hashes](../kv260_offline_matrix/projections/parallel-results.json) and [previous operator timing](../kv260_offline_matrix/physical/khh2-ooc-proj4-registered-01/summary.json).
