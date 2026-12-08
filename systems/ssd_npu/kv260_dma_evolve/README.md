# KV260 Gemma evolution campaign

The physical objective is delivered Gemma 3 270M output tokens/s. The current board reference uses the four-port KHH2 vocabulary head and a CPU model body. The Gen3b result uses a two-port head and offloads 17 prefill FFNs. Hybrid img02 reached the board and failed the held-out token gate. The separate img03 scalar decoder completed both whole-request RTL simulations. [Original fixed physical contract](physical-contract.md)

## Current results

| Candidate and boundary | Prompt-to-final tokens/s | Post-first tokens/s | Compared scope |
|---|---:|---:|---|
| KHH2 img04, board, libc .18 | **10.5558** | **16.7478** | Head-only physical incumbent. Matched CPU control 7.0475 / 9.3561. [Board control](roofline/khh2-libc18-control/README.md) |
| Gen3b stock, board, libc .18 | 9.5652 | 13.7035 | Coherent result buffer, 17 prefill FFNs, QKV off, NEON. |
| Gen3b cacheable, board, libc .18 | **9.9187** | **13.7002** | Same firmware as stock. Median paired changes **+3.6414% / −0.0442%**. [Board crossover](gen23/cacheable-return/README.md) |
| Hybrid img02, board, libc .18 | Rejected | Rejected | Routed and programmed; four shadowed short/storage qualifications passed. Per-call holdout first diverged at token 8 (expected 506, got 496). Only the combined physical body paths reproduced that mismatch in the four-arm diagnostic. The timed cohort never started. Starter restored. [Route and rejection](results/hybrid-img02/README.md) · [Four-arm diagnosis](results/hybrid-img02/diagnostic/README.md) |
| Resident img03 short, RTL MMIO cycles at assumed 125 MHz | **15.0339** | **17.5569** | Single six-position prompt, 16 outputs, 15 feedback positions, synthetic 24/12 DDR response. Host tokenization, launch and delivery fall outside the timing interval. [Accepted short trace](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/c9e44e1f978a7596c35abc9ca2a3c600aed4aaa8/designs/gemma_decoder/tb/ffn4/evidence/short16-lines1-24-12) |
| Resident img03 storage, RTL MMIO cycles at assumed 125 MHz | **8.9028** | **16.9817** | 28 prompt positions plus 15 feedback positions. All 16 native and Ollama IDs and all 83 delivered bytes matched. [Accepted storage trace](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/f0da16387295273d874e0f2a6173803bdacd23d7/designs/gemma_decoder/tb/ffn4/evidence/storage16-lines1-24-12) |
| Resident img03 short + storage, same RTL and clock assumption | **11.1832** | **17.2645** | 32 outputs divided by the summed MMIO intervals and 30 divided by the summed post-first intervals. One deterministic simulation per prompt; physical rates remain unmeasured. [Reproduction and traffic](results/README.md) |
| Resident img03 R2, whole-top synthesis | Pending | Pending | 87,998 LUTs (75.13%), 35,776 FFs, 41.5 BRAM tiles, 76 DSPs. Physical rate and routed timing are pending. Historical +3% comparison allows 81.774 ms above the paired scalar MMIO interval. [Synthesis and signed R49 budget](results/resident-r2-r49/README.md) |
| Two-pass nibble head, modeled 125 MHz / 6 GB/s | 11.800 | 18.775 | Replaces only head and embedding work in the scalar traces. The injected-stall lane scenario gives 11.496 / 18.016. The full-vocabulary commands below are now measured. Full-request rates and routed area for the nibble design remain open. [Measured first-pass lane and model](results/resident-r2-r49/README.md#which-part-of-the-nibble-design-was-measured) |
| Paired short2, full decoder RTL | Two-output diagnostic | One feedback step | One prompt pair saved 402,204 clocks (+1.223% fixed-clock throughput); second-position private scratch added 1,110,960 clocks on six local ops. [Same-binary scalar comparison](results/matched-rtl/README.md) |
| N4H1, whole-vocabulary endpoint RTL | Two head calls | Pending | At 125 MHz / 12 GB/s with periodic stalls disabled, short position 0 used 32.286% fewer clocks and storage position 6 used 19.754% fewer. Both matched the native score bits and ID. [Matched endpoint receipts](results/matched-rtl/README.md) |
| RMSNorm op4, endpoint RTL | Projected +3.834% vs scalar | Pending | 640-word op4 fell from 7,156 to 5,248 clocks; 256-word op4 fell from 2,931 to 2,175. Whole-request projection weights measured savings by scalar command counts. [Endpoint and projection scope](results/matched-rtl/README.md) |
| Shared N4H1 quartet and RMSNorm integration | Pending | Pending | N4+RMS saved 11,412 clocks on the complete first layer with 53,664 output bytes and AXI counts unchanged. KV260 held 398,884,864 bytes across seven arenas and compiled the unbound module. [Source, checks and scope](results/n4rms-quartet/README.md) |

Board rates use three rounds of the six-position short and 28-position storage prompts, each delivering 16 tokens. Each round divides 32 by the sum of in-process prompt-to-final seconds and 30 by the sum of post-first seconds. Each column uses its own median. KHH2 and Gen3b used different firmware and were benchmarked in separate trials. The two Gen3b arms were interleaved. [Traffic, footprint, clock domains and applicable ceiling](results/README.md)

## Earlier campaign results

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
