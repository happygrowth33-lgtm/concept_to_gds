# KV260 Gemma campaign ledger

Started 2026-12-06. Integration parent `cf70dc54ed156a69b05277fd0d496288e9a1ca12`. Frozen [experiment contract](contract.json) SHA-256 `f7b0db97130fc019d865eb868a32c31247fd443d51b43c5500c2547ca8ade95c`. The product metric is delivered model tokens per second on one physical KV260, including prefill and output consumption. Resource counts and transport throughput diagnose bottlenecks. They have their own units and measurement boundaries.

## Physical KV260 performance

**Campaign stopped at the user’s request (2026-12-06 12:59:38 UTC, ledger observation).** The last successful board measurement was KHH1 at 213⅓ MHz with **11.3830 end-to-end output token/s**. The board was restored following that run. The four-port KHH2 candidate completed offline qualification. Its physical campaign ended before the image was loaded, so its delivered rate and promotion decision remain unknown.

Gemma 3 270M Q8_0, warm batch 1, two prompts × 16 generated tokens, three paired rounds. End-to-end includes prefill and delivery. Decode throughput is the reciprocal of mean inter-token latency. Each percentage compares three within-round ratios against that session's external tuned CPU. Independent Ollama token IDs and output bytes were replayed for every reported query.

| Physical experiment | PL MHz / DDR ports | Routed LUT / FF / DSP / BRAM / URAM | End-to-end output token/s | Decode token/s | Paired change vs CPU | GB/s and measurement boundary | Qualification / decision |
|---|---:|---|---:|---:|---:|---|---|
| [CPU tuning](evidence/cpu-combo/verdict.json) | CPU only | — | 9.2448 | Unknown | +4.08% vs CPU parent | Unknown | 14/14 exact, kept |
| [KHC1 signed projection row](evidence/khc1-img-02-model/model-result.json) | 200 / 2 | 5,983 / 4,744 / 0 / 4 / 0 | 9.1603 | 12.11 | −0.56% | 6.384 in separate DDR scan | 22/22 exact, rejected for speed |
| [KHH1 whole output head](evidence/khh1-img-01-model/model-result.json) | 200 / 2 | 13,954 / 9,117 / 4 / 4 / 0 | 11.1998 | 15.85 | +20.90% | 6.385 in timed head | 22/22 exact, 96/96 heads certified, kept |
| [KHH1 clock ECO](evidence/khh1-img-02-213m-model/model-result.json) | 213⅓ / 2 | 13,954 / 9,117 / 4 / 4 / 0 | **11.3830** | **16.21** | **+22.91%** | **6.751** in timed head | 22/22 exact, 96/96 heads certified, fastest measured |
| KHH2 four-way vocabulary split | Target 200 / 4 | Unconfirmed | Unmeasured | Unmeasured | Unmeasured | Unmeasured | Stopped before deployment, 1,024 sampled rows passed offline |

Each KHH1 head read 178,259,296 bytes per generated token according to device counters. Raising the fabric frequency gave +1.64% end-to-end across the two KHH1 sessions. The CPU, runtime, driver, input prompts, model and independent oracle were held fixed. The physical fabric frequencies are derived from the observed PL reference and Vivado MMCM configuration. Measured power and joules/token remain unknown.

[213⅓ MHz firmware](delivery/khh1-img-02-213m-firmware.tar.gz) · [kernel module and runtime for both KHH1 frequencies](delivery/khh1-img-01-aarch64.tar.gz) · [raw per-query records](evidence/khh1-img-02-213m-model/model/runs.jsonl) · [hardware counters](evidence/khh1-img-02-213m-model/device-result.json) · [restore confirmation](evidence/khh1-img-02-213m-model/restore.txt).

## Experiment lineage

The earlier single GPIO row motivated a bulk DDR reader. KHC1 doubled scan bandwidth with a second port but offloaded too little model work to improve application throughput. Claude's signed-score tile, Antigravity's DDR reader, Codex integration and the board runtime then evaluated all vocabulary rows on each token in KHH1. A clock ECO reused the routed placement. KHH2 reached offline verification of four concurrent physical weight streams before the stop. Numerical verification, routed timing and the final board test have separate evidence below.

The [event ledger](events.jsonl) links each qualified result or rejection to its evidence. Missing stage metrics and billing data are recorded as unknown. Report observation time, role, candidate and parent, Git/RTL/tool identity, command, input and output digests and stage for each recorded outcome. Retain rejected and incomplete runs. Where a provider omits a usage or billing field it stays unknown. Count each native response once across all receipt sets; one provider conversation can have multiple separately attributed tasks.

## Measurement sequence

1. Pin the [full-model benchmark](../gemma_board/spec.md), original oracle, [model/prompt/timer identities](../gemma_board/contract.json) and [transport interface](transport-v1.md).
2. Record independent RTL and formal checks on exact compute and transport behavior. Tag whether evidence came from simulation, formal or generic synthesis.
3. Fit the selected integration in Vivado. Record utilized/available LUTs, FFs, DSPs, BRAM and URAM, setup/hold slack, clocks, route status and bitstream/overlay hashes.
4. Use one board owner for image readback, DMA bytes, cycles, checksum, error status, physical clock and restoration. Record wall times, unique buffer sizes and repeat counts alongside PL counters.
5. Measure application tokens/s only under the frozen benchmark after full-model in-path execution is evidenced. Log failed attempts, unavailable measurements and subsequent remediation.

## Recorded evidence

The [event ledger](events.jsonl) pins report digests and the earlier physical control. [KHC1 mode 2](projection-v1.md) extends the original KHB1 transport with an exact 640-element model row. It is a versioned candidate extension to the unchanged full-model metric.

| Physical reference from earlier campaign | CPU | CPU plus PL | Result |
|---|---:|---:|---|
| End-to-end medians, matched two prompts, three rounds | 8.7677 token/s | 6.2531 token/s | Rejected Q8D1 GPIO candidate for serving speed |
| Q8D1 route, Vivado 2022.2 at 100 MHz | | 2,246 LUT, 2,614 FF, 0 DSP/BRAM/URAM | +3.974 ns setup and +0.013 ns hold |

The exact Q8D1 row consumed 420 CSR transactions via GPIO. Those historical runs motivate the bulk-transport experiment. They are excluded from current campaign improvements, experiment totals and engineering usage.

To verify this archive locally, run `python3 systems/ssd_npu/kv260_max_campaign/verify.py` from the ledger checkout. The verifier checks frozen inputs and every archived digest, deduplicates native engineering receipts, rebuilds the three-arm performance decisions from raw board times, and compares all delivered bytes and token IDs against the independent Ollama oracle.

### Current results

| Stage and candidate | Evidence | Interpretation |
|---|---|---|
| Physical KV260, CPU NEON sampler and A53 tuning | [14 per-query observations](evidence/cpu-combo/board.json), [paired gate](evidence/cpu-combo/verdict.json) | **9.2448 output token/s**, matched CPU 8.8970. Three paired gains of +4.597%, +3.794%, +4.076%. All 14 outputs including held-out checks matched. No PL in the inference path. |
| KHB1 split AXI4-Lite transactions and DDR descriptor checks | [Independent Icarus Verilog replay](evidence/control-sim/result.txt) | Passed directed RTL simulation at source revision `72fa1a6`. |

The paired CPU experiment used two search prompts, an additional correctness-only prompt, and 16 output tokens per query. The shape, clock target and CPU/PL deployment state are recorded in the contract and per-event fields. Clock readback during this CPU trial and marginal provider charges are unknown. The earlier GPIO experiment remains a separate cohort. Exact argv, source commits and local evidence digests are in the event ledger.

The integrated KHC1 simulation at `b5e3f0d` exercised single and dual high-performance ports, signed row results, transaction backpressure and an interrupted row. [Replay outputs](evidence/khc-sim/result.txt) are from behavioral DDR. An extra run configured to expect the KHB1-only identity failed its ID check on the KHC1 shell. The correct KHC1 test verified transport modes 0 and 1 and computation mode 2. A separate [KHH1 whole-vocabulary head candidate](head-v1.md) must qualify its CPU fallback/certification and board deployment before its application rate can enter comparison.

**FPGA build attempts.** The original HP reader failed elaboration on a negative-width field; no Git snapshot exists for that attempt. The first KHC1 build (`b5e3f0d`) failed Vivado block design validation because the nominal 100 MHz input differed from the PS-reported 99,999,001 Hz. The second build (`ff5e22b`) derives the reference from the PS configuration. [Initial Vivado errors](evidence/image-01/errors.txt) · [source checksums](evidence/image-01/sources.sha256).

**Numeric evidence for whole-head exploration.** The Q40 host replay enclosed 8,388,608 reference logits across 32 greedy selections. A separate RTL test checked 128 selected rows. [Host replay](evidence/certified-head/measured.json) · [RTL subset](evidence/certified-head/slice-evidence.json). These experiments measured numerical agreement.

**Single head tile.** The Claude RTL completed 80 replay commands covering the full pinned vocabulary for 32 captured inputs and matching the integer reference. Yosys mapped 35 DSP48E2, 3,550 individual LUT primitives and 2,862 FFs for one tile. These are synthesis counts. [Replay summary](evidence/head-tile/replay-summary.json) · [mapping breakdown](evidence/head-tile/synthesis.txt).

**Dual-tile KHH1 shell.** The integrated shell matched 256 ranked score/ID pairs and 64 checksums on 512 captured sample rows. The control proof covered 18 steps. The standalone Yosys mapping used 72 DSP48E2, 4 RAMB36E2, 9,225 LUT primitives and 6,748 FFs, excluding PS and interconnect. [RTL replay](evidence/dual-head-shell/captured.log) · [bounded proof](evidence/dual-head-shell/formal.txt) · [mapping](evidence/dual-head-shell/xcup.txt).

The standalone Antigravity reader passed six transfer vectors, three injected AXI faults, a mid-burst reset and 12-cycle bounded assertions. Its 178 MB board transfer plan awaits physical results. [Reader regression](evidence/transport-reader/sim.log) · [bounded proof result](evidence/transport-reader/formal-verdict.txt).

### Permanent source snapshots

- [Antigravity transport RTL and original reports](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/ec30263cd2498399376e9b60b07c0cdcf611ca24/designs/kv260_hp_reader)
- [Claude compute tile and original reports](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/7addefc60a9b3da46c1835ff7ab2f7a5e00ebe16/designs/kv_q8_head)
- [Compound CPU trial and qualification](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/8090bdc6b8544320f7d0c65d97ce758b626f48be/systems/ssd_npu/gemma_bulk/evidence/cpu-combo)

### Engineering token accounting

**The initial accounting snapshot covered 263,546,605 engineering tokens.** Its Codex cutoff was 12:52:32 UTC on 2026-12-06. These include 261,662,717 repeated cache reads. This subtotal covers 1,255 Codex responses from six direct roles, 27 Claude messages and 28 Antigravity messages. The Codex component was 245,740,506 input plus 288,133 output, including 244,525,440 cached input and 53,614 reasoning output. Per-role native receipts and checkpoint cutoffs allow independent reconciliation. Additional nested roles and calls after the snapshot remain outside this subtotal. Actual USD charged, per-run allocation of subscriptions, hardware power and electricity costs are unknown. [Codex source receipt breakdown](evidence/usage/codex-through-125232Z.json).

The later four-port peer reviews add 1,054,397 Claude tokens and 6,179,403 Antigravity tokens, bringing the scoped subtotal to **270,780,405 engineering tokens** at the final archived snapshot. Later Codex receipts, nested roles outside the scope, and actual charges remain unaccounted. [Claude receipts](evidence/usage/claude-fourway-review.json) · [Antigravity receipts](evidence/usage/agy-fourway-review.json).

| Codex campaign role | Measured tokens including cache reads |
|---|---:|
| coordinator | 44,126,229 |
| cost_telemetry | 29,437,179 |
| gemma_npu_port | 42,394,949 |
| gemma_board | 50,746,181 |
| asic_evidence | 73,210,065 |
| harness_instrument | 6,114,036 |

Claude Fable 5.2 reported **8,135,211 engineering tokens** on its compute implementation assignment, including **7,974,586 cache reads**. The remainder comprised 56 fresh input, 91,418 cache-write and 69,151 output tokens. The 25,930 thinking tokens are included in output. The exact native prompt turn had 53 usage snapshots for 27 unique assistant messages. Counts include repeated reads of prior context. This is a measured subtotal for one role. Provider-reported USD, billed USD and subscription allocation for this run are unknown. [Sanitized per-message usage](evidence/usage/claude-compute.json).

Antigravity's Gemini 4 Carbon (High) reported **9,382,755 tokens across known components** for the transport implementation and verification follow-up. These include 139,812 input, 9,162,691 cache-read and 80,252 output tokens, including 29,981 thinking tokens. Cache-write usage was absent. The 28 unique message IDs matched two independent native storage views of the same generations. Together the two metered assignments account for **17,517,966 observed tokens**, including 17,137,277 cache reads. Coordinator, Codex workers, separate tasks and billed costs are outside this subtotal. [Sanitized Antigravity usage](evidence/usage/agy-transport.json).

**khc1-img-02 physical implementation.** Verified formatted package at 200 MHz constrained. Post-route setup slack +0.122 ns and hold slack +0.012 ns. Vivado reports 5,983 LUT, 4,744 FF, 0 DSP, 4 BRAM tiles and 0 URAM. All 10,307 nets requiring routing were routed. [Timing report](evidence/khc1-img-02/timing.rpt) · [device utilization](evidence/khc1-img-02/utilization.rpt) · [route status](evidence/khc1-img-02/route.rpt).

**KHC1 board attempts.** Attempt 01 stopped before programming because the initial staging directory prohibited execution. Attempt 02 loaded the expected image and the board reported a 99,999,999 Hz PL0 reference; the driver returned EIO before DMA or inference. The starter image was restored. [First attempt](evidence/khc1-board/deploy-01.json) · [second attempt](evidence/khc1-board/deploy-02.json).

**KHC1 board attempt 03.** The dual 128-bit DDR ports delivered **6.3837 GB/s** versus **3.1971 GB/s** on one port, with a median paired speedup of **1.9973×**. Each pass read 178,257,920 unique bytes. The weighted wall rates include per-pass checks and exclude the one-time fill and oracle setup (483.4 and 468.8 ms). Six physical row fixtures matched all 480 expected signed partials. The observed 99,999,999 Hz PL0 reference and routed 2× MMCM imply a 199,999,998 Hz fabric clock. [Raw transfers](evidence/khc1-board/bandwidth.jsonl) · [clock and rate metrics](evidence/khc1-board/bandwidth-clock.json) · [row qualification](evidence/khc1-board/row.json).

### Deployment artifacts

[KHC1 firmware bundle](delivery/khc1-img-02-firmware.tar.gz) contains the exact board-loaded binary, DTBO, shell descriptor and their SHA-256 manifest. Extract to a fresh directory, then run `shasum -a 256 -c SHA256SUMS` there. The ELF/kernel driver is a separate board-kernel-specific artifact. Vivado produced the unconverted `out/image.bit` in local `build/kv260-max-campaign/khc1-img-02`. The Git-hosted bundle contains the bootgen-converted `kv260-q8-row.bit.bin` used for deployment.

[KHC1 AArch64 runtime and driver](delivery/khc1-img-02-aarch64.tar.gz) contains the exact host executables, shared libraries and kernel module collected by the board owner. The bundle expands to the original tar with digest `983769ac9ac0242eddc4115d9d8b174e9f29a0f9ff93a4d11a616463d7dff274`. Verify extracted files against the [member hashes](delivery/khc1-img-02-aarch64.sha256). The [target](delivery/khc1-img-02-kernel.txt) used Linux 5.15.0-1070-xilinx-zynqmp and GCC 11.4. Rebuild the kernel module with `make -C systems/ssd_npu/gemma_bulk/driver` against that kernel's headers. [Driver and runtime sources](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/985567c6350c6ffb575ae92d9aef7d5374930329/systems/ssd_npu/gemma_bulk) · [llama.cpp base](https://github.com/ggml-org/llama.cpp/tree/5f7e166cbf7b9ca928c7fad990098ef32358ac75) · [ggml license](delivery/licenses/ggml-MIT.txt) · [driver license](delivery/licenses/GPL-2.0.txt).

The KHC1 `routed.dcp` remains in the local Vivado guest under `/opt/vivado-installer/khc1-img-02/out/routed.dcp`, container `vivado-kv260-tools` in Lima instance `vivado-kv260`. The build owner reports SHA-256 `d13f7f2210ffe093eb8f2ecfb61a4015499dbdb08f10deefc57d6f1027340632`. The original host launcher was edited during the KHC1 run and its exact bytes are unavailable. Guest implementation and bootgen completed before the host wrapper exited 127. The recovered payload and source hashes were independently checked. The immutable Tcl and RTL are pinned at `ff5e22b`.

**khh1-img-01 physical implementation.** Verified formatted package at 200 MHz constrained. Post-route setup slack +0.344 ns and hold slack +0.011 ns. Vivado reports 13,954 LUT, 9,117 FF, 4 DSP, 4 BRAM tiles and 0 URAM. All 20,295 nets requiring routing were routed. [Timing report](evidence/khh1-img-01/timing.rpt) · [device utilization](evidence/khh1-img-01/utilization.rpt) · [route status](evidence/khh1-img-01/route.rpt).

[KHH1 200 MHz firmware bundle](delivery/khh1-img-01-firmware.tar.gz) contains the two-tile full-head bitstream, overlay, descriptor and member hashes. Its route used 4 DSPs; the earlier Yosys estimate of 72 DSP48E2 applied to the standalone synthesized shell. Four Vivado DRC advisories concern DSP output pipelining. The raw DCP remains in `/opt/vivado-installer/khh1-img-01/out/routed.dcp` under the same local guest, SHA-256 `609813b62af13f5a262888663e59f9b8c7a2b9ffb3bf1e8378fcc301de0aad51`.

Rebuild KHH1 from [the physical source](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/ad8a60391f712c1e2ed85e0df8a6fc00731b3d38/designs/kv260_hp_head) and the [exact Lima launcher](delivery/run-vivado-lima.sh) (SHA-256 `e278153ac280b07b27cef08c9294ead78c74fd7d32edffcef2c17f1ff92e2f43`). Run the launcher with the absolute design directory, a **fresh absolute output path**, and app name `kv260-head` under the documented Vivado 2022.2 guest. The input archive was `2b5b4cfaab8cb50e1c9af058e7578150ba2a9f96f4b6de116f3ff7d7c2fc2b0e`. Its generated image and physical STA apply to this routed build.

**KHC1 physical full-model result.** CPU + PL delivered **9.1603 token/s**, versus 9.2242 on the unchanged CPU binary and 9.1782 on the patched CPU-only arm. The median paired differences were -0.558% and -0.196%. All 22 answers matched the frozen token-ID and byte oracle, including the held-out prompt. The candidate missed the speed gates. The board restored the starter firmware. [Per-query times and actual hardware counters](evidence/khc1-img-02-model/model/runs.jsonl) · [paired decisions](evidence/khc1-img-02-model/model-result.json) · [restoration](evidence/khc1-img-02-model/restore.txt).

The runtime measured 96 PL calls, 1,920 dot32 blocks, 122,880 bytes and 12,746 hardware cycles across six search queries. The board owner reported concurrent binary transfer as a possible disturbance to the first PL short run; that observation was retained. KHC1 qualifies as an exact reference implementation and failed its speed promotion gate. The dual-port transport rate measures a different operation.

**KHH1 physical full-model result.** CPU + PL delivered **11.1998 token/s**, versus 9.2632 on the unchanged CPU binary and 9.2357 on the patched CPU-only arm. The median paired differences were +20.898% and +21.267%. All 22 answers matched the frozen token-ID and byte oracle, including the held-out prompt. The candidate passed both speed gates. The board restored the starter firmware. [Per-query times and actual hardware counters](evidence/khh1-img-01-model/model/runs.jsonl) · [paired decisions](evidence/khh1-img-01-model/model-result.json) · [restoration](evidence/khh1-img-01-model/restore.txt).

Across the six KHH1 rated PL queries, all 96 timed output-head calls were certified and consumed with zero native fallbacks. Counters account for 25,165,824 vocabulary rows, 16,106,127,360 Q8 multiply-accumulates and 17,112,892,416 bytes. The mean inter-token interval was 63.11 ms versus the external CPU's 81.76 ms. The reciprocal (15.85 versus 12.23 token/s) measures decode after first delivery. The primary application rate also includes prefill. [Board runtime and driver](delivery/khh1-img-01-aarch64.tar.gz) · [all board program hashes](delivery/khh1-img-01-aarch64.sha256) · [target kernel ABI](delivery/khh1-img-01-kernel.txt).

**khh1-img-02-213m physical implementation.** Verified formatted package at 213.333 MHz constrained. Post-route setup slack +0.032 ns and hold slack +0.011 ns. Vivado reports 13,954 LUT, 9,117 FF, 4 DSP, 4 BRAM tiles and 0 URAM. All 20,295 nets requiring routing were routed. [Timing report](evidence/khh1-img-02-213m/timing.rpt) · [device utilization](evidence/khh1-img-02-213m/utilization.rpt) · [route status](evidence/khh1-img-02-213m/route.rpt).

**KHH1 physical full-model result.** CPU + PL delivered **11.3830 token/s**, versus 9.2507 on the unchanged CPU binary and 9.2491 on the patched CPU-only arm. The median paired differences were +22.915% and +22.939%. All 22 answers matched the frozen token-ID and byte oracle, including the held-out prompt. The candidate passed both speed gates. The board restored the starter firmware. [Per-query times and actual hardware counters](evidence/khh1-img-02-213m-model/model/runs.jsonl) · [paired decisions](evidence/khh1-img-02-213m-model/model-result.json) · [restoration](evidence/khh1-img-02-213m-model/restore.txt).

**Four-port qualification.** The first directed test expected a successful write to unsupported mode 3; the RTL correctly returned an error. The corrected regression held the RTL fixed and verified 512 ranked pairs, 128 checksums, faults and recovery. Separate Claude checking found ten int64-overflow counterexamples and 5,512 completion-order tie reorderings on synthetic inputs. [Initial failure](evidence/khh2-qualification/first-sim.log) · [corrected replay](evidence/khh2-qualification/corrected-sim.log) · [four-way reference tests](evidence/khh2-qualification/HANDOFF.md) · [frozen four-port contract](evidence/khh2-qualification/four-port-spec.md).

The Antigravity review forecast a range of 12.80–13.18 E2E token/s conditional on four active streams and 16 KiB bank staggering. We retain its original assumptions to compare with the actual implementation and counters. [Pretrial engineering review](evidence/khh2-qualification/hp4-agi-review.md).
