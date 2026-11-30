# Storage concept to GDSII

The workflow combines two published approaches. Architect Labs uses an
executable contract, architecture models, and separate search and evaluation
workloads. Melten fixes acceptance targets before implementation, uses
measured interface delays to replay bottlenecks, and independently closes the
work against identified artifacts. The local program uses Python and Yosys
for the storage pilot's contracts and proofs. [Architect Labs' Frostbite methodology](https://architectlabs.com/blog/frostbite) · [Melten's storage methodology](https://melten.ai/blog/nvme-ssd-front-end-built-in-7-days/) · [Melten's closure methodology](https://melten.ai/blog/llm-accelerator-built-in-five-days/)

| Stage | Input and evidence |
| --- | --- |
| Concept and requirements | Record the product intent, boundary, objective and acceptance plan. Freeze their hashes along with the executable contract, build recipe and independent checker. |
| Architecture search | Predict scan cycles and p99 for one- and two-stage elastic pipelines before running EDA. Compare predictions with RTL for each public workload. |
| Implementation | Evaluate deterministic alternatives or run fresh Codex architecture and RTL sessions with a fixed round budget. The campaign archives source and rejects writes to frozen contract and verification files. |
| Qualification | Pass public reference-model tests, inductive protocol assertions, actual place and route, post-route timing, and mapped-netlist replay. Rank only eligible designs. |
| Independent close | Replay owner-supplied arrival, sink-ready and reset schedules against candidate RTL and the exact archived mapped netlist. Independently recompute outputs and latency from raw interface observations. Select a candidate that also passes the frozen holdout. |
| Release and audit | Hash the chosen GDSII with the candidate RTL, netlist, SDC, DEF, SPEF, EDA evidence and raw traces. A separate verification command re-scores the saved traces and checks hashes and selection. |

For a new design, use the [concept drafting CLI](../README.md#start-from-a-concept)
to create a reviewable contract, software reference, verification and initial
RTL. The release checker in this pilot is specialized to the
[storage filter contract](../designs/storage_filter/spec.md).

## Reproduce a release

Run from the repository root after `make setup`. Use a new program name for
each fresh freeze and use matching names throughout.

```sh
PY=.tools/venv/bin/python
"$PY" scripts/acceptance/demo_plan.py build/my-release-input
"$PY" scripts/storage-program.py freeze my-release --plan build/my-release-input/plan.json
"$PY" scripts/storage-model.py > build/storage-programs/my-release/model-predictions.json
"$PY" scripts/storage-program.py run my-release --sweep
"$PY" scripts/storage-model.py --campaign build/campaigns/my-release \
  > build/storage-programs/my-release/model-comparison.json
"$PY" scripts/storage-program.py close my-release --plan build/my-release-input/plan.json
"$PY" scripts/storage-program.py verify my-release --plan build/my-release-input/plan.json
```

`run --agent-rounds 2` adds two live Codex rounds before closure. The runner
does not read the acceptance inputs during design search. For a true holdout,
keep those files under the release owner's control and make them available
only to freeze and close in an appropriately isolated environment. The
bundled synthetic fixture is public and tests the workflow. Raw traces
include offered data and should be stored accordingly.

A replay scenario describes when a source record becomes available, which
cycles the sink is stalled, and when reset occurs. Each record carries an
eight-lane INT8 query, an eight-lane INT8 vector and an unsigned threshold.
The driver has no expected distances or decisions. The checker validates
observed input and output handshakes, exact scores, order, stability and
reset flush, then checks the completion and p99 budgets. Latency is measured
from input acceptance to output retirement. The release package also
preserves the number of matching records discarded by reset.

Use board- or controller-derived timelines when available. The pilot uses
synthetic timelines, Nangate45, and estimated power from default activity.
It closes a research GDSII for the compute block. Device-level NVMe, flash
persistence, board measurements and foundry physical signoff require their
own evidence before a production release.

## Local Gemma proposer

A small local model can choose a bounded experiment. Install or start Ollama
on the loopback interface and pull `gemma3:270m`. On a fresh frozen program,
run the proposer in place of `storage-program.py run --sweep`.

```sh
ollama pull gemma3:270m
.tools/venv/bin/python scripts/storage-gemma.py my-release
```

Gemma chooses a baseline smoke test or a comparison with the existing
pipelined implementation. Its only input is a public experiment description.
The runner validates the JSON choice and records the model digest and freeze
digest in `gemma-proposal.json`. The frozen RTL and netlist acceptance checks,
GDS hashes, ranking rules, and offline `verify` remain the release authority.
The offline verifier needs the original frozen plan and release package.
