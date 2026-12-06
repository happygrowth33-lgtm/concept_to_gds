# Concept to GDSII

A local, spec-driven accelerator design workspace. Codex drafts the hardware
contract, develops verification from that contract, implements RTL, and
iterates on measured results. Icarus Verilog, Yosys, OpenROAD and KLayout
provide the checks and artifacts. [Workspace design instructions](AGENTS.md)

The workflow draws on Architect Labs' use of workload, functional, timing,
area and power feedback to co-optimize accelerator designs.
[Architect Labs' Redwood write-up](https://architectlabs.com/blog/redwood)

## Run the NPU tile

On macOS, put Git, uv, OpenROAD, Yosys, Icarus Verilog, GNU Make (`gmake`), and
GNU time (`gtime`) on your PATH. Setup checks the tools, pins OpenROAD Flow
Scripts, and installs Python packages into a workspace-local environment.
This checkout was validated with OpenROAD `533abfc` and Yosys `0.64`.

```sh
make setup
make DESIGN=gemm_tile NUM_CORES=4 check
```

The [gemm_tile contract](designs/gemm_tile/spec.md) describes a 4 × 4 streaming
INT8 matrix-multiply tile with 16 MAC lanes and INT32 output rows. The check
runs reference-model simulation and formal verification, then synthesizes,
places and routes the tile. It verifies GDSII stream-out, post-route timing,
detailed-router violations and a zero-delay benchmark on the final mapped
netlist. The tile provides the tensor compute datapath. SRAM, DMA, command
scheduling, and a host runtime are outside its interface.

The direct run writes GDSII, DEF, ODB, the mapped netlist and parasitics to
`build/results/nangate45/gemm_tile/base/`. OpenROAD logs and functional
evidence live under `build/logs/` and `build/verify/`. `make check` without a
design name still runs the small [pulse counter](designs/pulse_counter/spec.md).

Nangate45 is a research platform. Fabrication requires a manufacturable PDK
and its full timing, DRC, LVS and other signoff flows.
[OpenROAD's Nangate45 platform notes](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/blob/afbcb1afc4f7b8a9225fd1c63ae5159bb220282f/flow/platforms/nangate45/README.md)

## Run an agent campaign

```sh
.tools/venv/bin/python scripts/campaign.py npu-area --agent-rounds 2
```

The campaign evaluates the baseline, then starts fresh Codex architecture and
implementation sessions for each round. The architecture session reads the
incumbent's metrics and the most recent attempt's outcome. The implementation
session proposes RTL in a temporary workspace. The runner checks hashes of
the specification, golden model, testbench, formal properties, timing
constraints, and floorplan before evaluating the candidate.

Candidates must fit the frozen functional, workload, timing, routing, area
and estimated-power budgets in [targets.json](designs/gemm_tile/targets.json).
The tile also requires the mapped-netlist benchmark to reproduce the RTL
cycle count. The default objective ranks eligible attempts by post-route area
then power. Use `--objective power` to prioritize estimated power. The estimates
use the flow's default switching activity.

Use the same campaign name and settings to inspect the winner or add rounds.
Each attempt has an isolated build and an archived source snapshot. Interrupted
attempts remain in the journal. Use `--candidate-rtl /absolute/path/to/rtl` to
evaluate a hand-authored alternative through the same gates. Look under
`build/campaigns/<name>/` for agent handoffs, raw EDA outputs, verification logs,
and `summary.json`, which identifies the winning RTL and hashes its GDSII.
Live rounds require an authenticated Codex CLI and use its configured account
and model. Omitting `--agent-rounds` evaluates the baseline without a model call.

## Start from a concept

Write a brief with the target operator or workload, numeric formats, latency
and bandwidth goals, interface constraints, and PDK.

```sh
.tools/venv/bin/python scripts/draft-design.py my_accel /path/to/concept.md
.tools/venv/bin/python scripts/campaign.py my-accel-area --design my_accel --agent-rounds 2
```

The draft process uses separate sessions for the contract, verification
collateral, and baseline RTL. Verification is written before RTL is available.
Each stage checks the previous stage's files for changes. The draft runs the
cycle benchmark and formal checks before installing the design under `designs/`.
Review the specification, assumptions, and coverage before optimizing against
the frozen draft. Handoffs and tool logs live under `build/drafts/`.

## AI-native storage

The [storage workflow](docs/storage-workflow.md) uses an executable workload
contract and two routed implementations of a near-data embedding filter.
It reports throughput, p99 and host payload estimates per workload, with
separate post-route timing, area and estimated power.

### Concept-to-GDS release program

The [release program](docs/concept-to-gds.md) adds a concept and acceptance
freeze, architecture cost modeling, independent transaction replay against
RTL and the mapped netlist, and a hash-bound GDSII package.

### KV-attention evolution baseline

The [KV-attention specification](designs/kv_attention/spec.md) defines the
tagged page interface and fixed-point arithmetic for the single-page
implementation. Use the `kv-attention-baseline-v1` tag as the common parent
for double-buffered and page-parallel candidates.

From each candidate checkout, replace the values below with the path to the
main checkout and a fresh absolute build directory. The main checkout
provides the pinned EDA tools. The candidate checkout provides the design.

```sh
project=/absolute/path/to/main-checkout
output=/absolute/path/to/candidate-build
make -C "$project" DESIGN=kv_attention PLATFORM=nangate45 \
  DESIGN_DIR="$PWD/designs/kv_attention" BUILD="$output" NUM_CORES=4 check
make -C "$project" DESIGN=kv_attention PLATFORM=nangate45 \
  DESIGN_DIR="$PWD/designs/kv_attention" BUILD="$output" netlist-sim
```

Compare the same golden vectors, benchmark counts, and timing constraints
across candidates. Change the shared contract in its own revision and rerun
any affected comparisons.

The [KV attention agent workflow](scripts/agent-harness/README.md) uses pinned Git revisions to qualify RTL for a KV260 bitstream or Nangate45 research GDSII.
