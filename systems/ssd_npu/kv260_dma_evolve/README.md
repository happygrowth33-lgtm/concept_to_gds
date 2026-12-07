# KV260 Gemma evolution campaign

The physical objective is delivered Gemma 3 270M output tokens/s. Use 3 pinned workers on CPUs 0–2, poll=0, a 200 MHz fabric output head and a 125 MHz layer-zero prefill engine. Compare transport modes on the same candidate firmware, CPU frequency, boot and software. [Frozen physical contract and six-round ordering](physical-contract.md).

| Branch of the experiment | Evidence | Outcome |
|---|---|---|
| Starting image, native gate/up vs PFL MMIO | [Three-worker board cohort, 17 oracle checks](baseline/replay.json) | Native 9.1145 vs MMIO 8.9537 delivered tok/s. Median paired change −2.056%. Native is the reference. |
| Eliminate only result readback | [Recalculation from individual requests](baseline/replay.json) | The modeled median paired upper gain is +1.913% vs MMIO and −0.183% vs native, assuming all other intervals stay fixed. |
| CPU-only poll=50 vs 0 | [Physical sibling](host-candidates/poll.json) | −0.219% median paired. Keep poll=0. |
| MMIO spin vs sleep | [Physical sibling](host-candidates/sleep.json) | Sleep −1.532% median paired. Keep spin. |
| Gen1, hardware row-result DMA | [Independent RTL and driver evidence](verification/release.sha256) · [42-receipt physical cohort](gen1/README.md) | All 42 requests exact. DMA 9.0865 vs native 9.1409 and MMIO 8.9979 delivered tok/s. Median paired change −0.843% vs native, +0.906% vs MMIO. Rate gate not passed. The cohort ran beside `unattended-upgrades` and is diagnostic. |
| Four-port KHH2 head, 200 MHz | [Physical cohort and preregistered calibration](roofline/README.md) | 10.37569 delivered tok/s vs same-cohort CPU 6.91446. 11.99560 GB/s of observed fabric traffic for this head. |
| Vocabulary-head search | [Four automatic mutations, full model-weight replays](search/history/complete.json) | Selected a 16-row refinement group for its lower modeled AXI cost. It has no board result. |

On the old four-worker evidence the longest median host interval occurred outside the kernel inside the ioctl. The new three-worker measurement shifted the largest exclusive stage to MMIO result reads, 67.131 ms per short/storage pair. The [metered preliminary analysis](continuation/) is retained alongside the new evidence, so the shift is visible. The qualified board verdict controls physical inheritance. The offline head lineage has its own parent.

## Engineering cost and status

[Per-invocation usage and provider subtotals](usage.json) include input, cache reads and writes, output, separately identified reasoning, CLI elapsed time and the provider’s reported list cost. Run `python3 systems/ssd_npu/kv260_dma_evolve/usage.py` to recompute the figures. Unknown provider charges and unmetered calls are explicit. Board-generated tokens use the immutable real-model oracle. Engineering tokens count the LLM interactions used to build and review designs.

The [physical-head comparison](roofline/README.md) reports different time boundaries and the [operator index](operators/README.md) tracks off-board numerical findings.

## Bounded unattended search

The runner asks real Claude Code for a change to one of three physical design variables, compiles the proposed configuration, and scans the pinned GGUF head for each of 16 development inputs. It recomputes both the parent and child, checks the exact top-two scores and IDs against frozen binary captures, checks the existing Q40 certificate, and reconstructs dual-port cycles from the access counts. An exact candidate with strictly lower mean ideal cycles becomes the next local parent. Each model call reserves its slot before launch. A failure keeps the old parent. Four generations are allowed, and then both initial and final parents are replayed on 16 previously captured storage inputs. The development process has seen these prompts before. A new hardware requirement needs an unseen acceptance cohort.

| Round | Proposed bits / rows per group / seed reads | Mean modeled cycles, 16 short inputs | Local decision |
|---|---|---:|---|
| Initial | 6 / 128 / 0 | 4,443,059 | Starting point |
| 1 | 5 / 128 / 0 | 5,297,979 | Rejected |
| 2 | 6 / 64 / 0 | 4,389,679 | Selected |
| 3 | 6 / 32 / 0 | 4,359,674 | Selected |
| 4 | 6 / 16 / 0 | 4,343,141.5 | Selected |

On the storage input set, mean modeled cycles fell from 4,607,959 to 4,373,189. Table capacity rose from 16 KiB to 128 KiB. These cycles assume a 16-byte beat each ideal cycle per port and exclude timing closure, command and memory stalls. [Parent/child receipts, evidence and usage](search/history/).

From the repository root, point `GEMMA_HEAD_GGUF` to the pinned model. Use a fresh private state directory for a new bounded campaign. Three commands control a running campaign.

```sh
p=systems/ssd_npu/kv260_dma_evolve
state=/absolute/path/to/head-search
python3 "$p/search/run.py" run "$state" --evaluator-dir "$p/decode"
python3 "$p/search/run.py" status "$state"
python3 "$p/search/run.py" stop "$state"
python3 "$p/search/run.py" resume "$state" --evaluator-dir "$p/decode"
```

Each invocation uses one lock and its reserved slots survive restarts. The stop marker interrupts active child processes. Completed campaigns return their stored result. Running the script in a detached terminal keeps the bounded campaign active after an interactive CLI exits. The historical run used `tmux` and one Claude Code Sonnet call per generation. Software estimates and physical decisions remain separate.

## Agent handback

- A hardware or runtime implementer provides a parent SHA, candidate SHA, changed files, hypothesis and failure modes. Use separate worktrees and unique build directories.
- The sole board operator captures acquisition source, firmware/driver/runtime hashes, complete raw per-request results, exact ID/byte and device checks, CPU load/clock, trial order and restored starter image. Evidence must pass the independent matching contract.
- A provider returns a sanitized machine-readable usage receipt. Cache-read, cache-write, output and elapsed time are recorded with the provider's convention. Missing receipts have unknown cost. Physical power and price/token require measured rail and actual billed dollars.
- The preliminary watcher checks for a local completed baseline, and for a local `handback.json` carrying generation, decision, evidence path/digest and next measurement. Its deadline is six hours and its two permitted preparatory calls were used. It never contacts the board or starts Vivado. A handback releases offline work; only the independent board evaluator can advance the physical parent.
