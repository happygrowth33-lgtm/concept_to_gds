# NEXUS agent harness pilot

Run parallel hardware hypotheses from the same KV SRAM parent. Each candidate
has a detached Git worktree and seven role homes. A home contains its rules,
the shared hardware-evidence skill, a mission with public contract context,
and its own run logs. The runner loads those files into each model's prompt.
The CLIs use their existing authentication and account configuration.

| Role | Runtime | Responsibility |
| --- | --- | --- |
| System architect | Claude | Workload, system KPI and acceptance boundary |
| Subsystem architect | Antigravity | SRAM, DMA, bus, attention integration and cycle hypothesis |
| IP architect | Codex read-only | Microarchitecture and discriminating test |
| RTL implementer | Codex workspace-write | Candidate RTL within the frozen file allowlist |
| Independent DV | Local Icarus Verilog and Yosys | Exact reference replay, formal properties and mapped replay |
| ASIC implementation | Local Yosys, OpenROAD and KLayout | Synthesis, place and route, physical checks and GDSII |
| Controller | Local Python and Git | Frozen parent, worktrees, budgets, scope and evidence |

From the workspace root after `make setup`, use Python 3.11 or newer and
choose a new run directory. Check out a commit that contains the
`kv_npu_sram` subsystem, or pass its commit, branch, or tag with `--parent`.
The controller resolves it to a commit hash and pins the installed OpenROAD
Flow Scripts revision.

```sh
run=build/nexus-pilot
python3 scripts/agent-harness/swarm.py prepare "$run" \
  --candidate 'baseline=Reproduce the pinned SRAM and attention path.' \
  --candidate 'overlap=Overlap local SRAM page assembly with compute.'
python3 scripts/agent-harness/swarm.py review "$run" overlap --dry-run
python3 scripts/agent-harness/swarm.py implement "$run" overlap --dry-run
python3 scripts/agent-harness/swarm.py check "$run" baseline
```

Omit `--dry-run` to dispatch the model roles. Reviews can run in parallel
subject to `--jobs`. A `review --role` or `implement` call accepts a
`--model` override. The implementation prompt includes excerpts from any
completed reviews for that candidate. A manually edited RTL candidate can
also use the same `check` command.

The checker creates its own checkout from the frozen parent, copies only
candidate RTL and uses the pinned verification collateral and constraints.
It runs the repository's KV SRAM checks and binds the measured cycles,
post-route setup and hold slack, routed standard-cell area, estimated
power, and detailed routing violations to a GDSII hash and artifact
manifest. A successful run writes `closure/<candidate>/verified.json`.
Each model's home records the raw transcript and measured elapsed time.
It records token usage when the provider exports a usage object.

This pilot demonstrates local public qualification for a Nangate45 research
layout. The independent release owner supplies any holdout and foundry
signoff required for product release.

## From concept to a qualified image

The system architect names a real trace and the event that marks completion.
For this experiment the host preloads up to four pages into a synchronous
single-port SRAM, issues START and polls the result. Thirty-six quantized
four-lane Gemma attention slices determine the score. Fourteen directed and
seeded queries check behavior. Each candidate receives the workload, register
map, arithmetic contract, fixed clock and allowed RTL paths in its worktree.
See the [register and memory contract](../../designs/kv_npu_sram/spec.md).

The evaluator reads the golden bus transactions, board wrapper and replay
bench from the owner-selected Git revision. It reads only three RTL files from
the candidate revision. It rejects changes outside those paths. Run the
controller from the trusted checkout with Python 3.11+, Icarus and Git.

```sh
parent=$(git rev-parse HEAD)
candidate=$(git rev-parse experiment/kv-pipelined-read)
python3 scripts/agent-harness/qualify.py --parent "$parent" --candidate "$candidate" \
  --target rtl --out build/score-pipelined
```

Fetch the experiment branch first if needed. A remote-tracking ref such as
`origin/experiment/kv-pipelined-read` also works. Use a fresh output directory
for every run. The score sums cycles from the accepted START write through the
first successful DONE status response under a fixed polling schedule. The run
fails on an output/error mismatch, reset during measurement, missing case or
incomplete replay. The public benchmark measures this attention slice; reserve
owner-held cases for generalization before product selection.

| Target | Environment | Acceptance evidence |
| --- | --- | --- |
| `rtl` | Python, Icarus | 50 exact results, 36 individual cycle measurements, total cycles and input hashes |
| `gds` | Same tools plus `make setup` and the repository ASIC dependencies | Above plus formal, mapped replay, routed setup/hold, area, estimated power, routing violations and GDS hash |
| `kv260` | Linux Vivado 2022.2 with K26 device support and `--board-repo /path/to/board-definitions` | Above RTL checks plus a timing-checked routed FPGA image, route/DRC reports and bitstream hash |

For a physical FPGA acceptance run, package the bitstream with Bootgen for
ZynqMP and compile the supplied overlay with `dtc -@`. On the KV260 compile
`test_npu.c` alongside `kv_gpio.h`, copy `acceptance.txt` as `vectors.txt`, and run the board test
with the package SHA256SUMS. The board runner checks the firmware identity,
replays the transactions, logs exact observed results and restores the starter
configuration. Record the board log against the bitstream hash. Hardware
latency requires an on-chip counter or trace of the chosen interval.

For human review, compare the same workload at the same clock. Enable
`--state-profile` for cycle counts in the original SRAM controller states.
In the first four-page example, fetching took 28 cycles and sending took 22.
After pipelining address issue these took 4 and 40 cycles. The follow-up is
to count SEND cycles with page-valid asserted and ready low, then decide
whether changing the consumer will improve end-to-end latency.

This workflow applies the interview's measurable kernel optimization and
engineering review principles to our RTL, FPGA and research ASIC targets.
[Richard Ho on TWIML](https://twimlai.com/podcast/twimlai/openais-jalapeo-bets-flexibility-cut-inference-costs)
