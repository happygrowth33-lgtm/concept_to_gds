# R18 M4 resident decoder

The corrected physical candidate is **resident-ffn4-rope-m4-img02**. M4 retains four attention lanes and replaces the lane memory mux and index arithmetic with counter-addressed memory. On the full decoder, Yosys mapped **24,860 fewer raw LUTs** than the R15 control, a 19.27% reduction. The measured core cases preserved the four-lane attention schedule. The target fabric clock is 125 MHz. The release allowlist is empty. Placement, routed timing, physical generation and token throughput remain open.

## Architecture decision

All four mappings target `gemma_decoder_kv260` with the same `synth_xilinx -family xcup -noiopad` flow. The totals include the entire decoder RTL. The processing system and SmartConnect are outside this map. The attention LUT column is an inclusive submodule count from the same full-top run.

| Candidate | Full-top LUT1–6 | Attention LUT1–6 | RAMB36 / RAMB18 | DSP48E2 | Core clocks per additional key |
| --- | ---: | ---: | ---: | ---: | ---: |
| R15, four lanes with mux | 129,025 | 52,318 | 29 / 31 | 250 | 609 |
| **M4, four lanes with counters** | **104,165** | **27,448** | **29 / 31** | **250** | **609** |
| Two lanes with mux | 107,181 | 30,463 | 29 / 27 | 242 | 1,086 |
| Two lanes with counters | 94,931 | 18,197 | 29 / 27 | 242 | 1,086 |

The two-lane counter variant saves another 9,234 raw LUTs and adds 477 clocks per additional visible key. M4 was selected for the physical build because it reduced mapped area while preserving the four-lane schedule. With seven keys, its unstalled core reports 6,420 clocks per layer and 115,560 across 18 layers. With 29 keys it reports 19,818 per layer and 356,724 total. The one-key case in the 1,008-query panel took 2,762 clocks. The remaining tested counts from 2–29 follow `2157 + 609 × keys`. The stalled AXI endpoint, including transport, needed 199,357 and 472,781 clocks across 18 layers for seven and 29 keys. [Architecture comparison](attention/area-comparison.json) · [Endpoint trace](attention/endpoint-replay.json) · [Full-top maps](mapping)

## Verification and provenance

- **Attention output.** M4 matched 2,359,296 FP32 outputs across 144 captured cases and 1,008 additional queries, each run in both ready and stalled transfer modes. Every query compared 1,024 words. The 1,008-query panel includes 360 held-out queries. The second candidate's results have their own scope. The four mode-specific CSVs contain the ordered case names, output counts and elapsed RTL clocks. The independent audit checked these records against the original case lists and CSV hashes. [M4 case audit](attention/peer-oracle-check.json) · [Scoreboard source](attention/acceptance/designs/gemma_gqa_attention/tb/sim.cpp)
- **Mapped RTL and frozen RTL.** The R15 control is `45165b397e5f185daa53e842737ba80e8979da01`. The four files at `29b79f25c8cfccabf56875ad9622e35e278cac34` pin the M4 RTL change. The Verilator source check matched the two AGY map stages. The corrected physical freeze at `cddbf3d8994523d876bcf92058f8ebfe21b98a84` reproduced the same four prepared source hashes, with 74 other staged RTL, include or memory files identical to R15. The physical source archive SHA-256 is `824a866efe8cecdf4fd559e930e0e135320a32f41e5a642b49557b9da05b9e3f`. Wrapper checks, elaboration, digest mutations, predecessor and guest-busy checks are retained. [Source proof](system/source-proof.json) · [Freeze preflight](freeze/preflight.json) · [Frozen member hashes](freeze/source-files.sha256)
- **Inputs.** The KV260 reread all four existing immutable arena files, 289,212,928 bytes in total. Rebinding the manifest copied zero payload bytes. For the corrected geometry, all 432 checkpoint shard comparisons and 847,232 native score comparisons matched. The private native capture, original model, arenas and board manifest are digest-bound. The first staging attempt was superseded before programming. [Canonical board receipt](staging/arena-staging-r18-img02-public.json) · [Native shard checks](staging/verified-shards.json) · [Supersession receipt](staging/superseded-before-programming.json)

The **seven-position nominal M4 system replay passed**. The six-token prompt and one feedback position completed 3,801 retirements in 29,590,016 clocks. The raw 365,194-byte event stream matched R15 byte for byte, including both delivered tokens, all 5,696 port records and all 126 FFN commands. All 121 available A53 FFN input/output cuts matched, and the checker rejected ten injected errors. Five early layer-17 cuts were absent from the native capture. The public archive includes the raw CSV, exit status 0 and empty stderr. The full private checker also checked the original numeric fixtures, executable, and source manifests. [Integrated receipt](system/receipt.json) · [Raw M4 trace](system/raw/full.csv) · [Frozen comparison contract](system/comparison-contract.txt)

## Release and physical queue

Runtime commit `1cab7143dd8b6968e8606566adf6b2138962d56b` binds version 3 to geometry `1104d75e7e280566fa5beb4e93bcba52399a430ed9ba720daf8ff6149abf7aa8`. The binding regression hashed 93 source members and rejected 30 cases, including the previous v2 source archive, the superseded M4 archive, substituted attention sources, a changed lane count, synthetic reports and replaced image bytes. In production, the controller must record hashes at the originating build container and verify the copies before independent review can approve an image. The packaged headers and driver were built for the board kernel ABI in an AArch64 guest. BTF generation was skipped because the kernel's vmlinux was unavailable. The module was not inserted. The public module log substitutes `BUILD_DIR` for the temporary build directory. [Binding results](binding/r18-binding.json) · [Package receipt](binding/r18-package.json) · [Origin collection procedure](binding/origin-sha256.sh) · [Source and archived digests](binding/lineage.json)

At **2026-12-07 23:38:18 UTC**, the corrected M4 controller was queued behind the live hybrid build. There was no M4 guest build output, originating image receipt or qualified image. The earlier M4 controller was retired before a guest build when a negative test exposed a Bash conditional that could skip a failed check. [Physical queue cutoff](freeze/queue-cutoff.json) · [Canonical physical source](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/cddbf3d8994523d876bcf92058f8ebfe21b98a84/designs/gemma_decoder/fpga/kv260)

## Throughput measurement boundaries

| Six-token short prompt | Post-first-token decode, tokens/s | Prompt-to-final, 16 delivered tokens/s |
| --- | ---: | ---: |
| KHH2 CPU body and physical four-port head, three measured rounds | 16.328 | 13.792 |
| R15 full decoder RTL, nominal responder at an assumed 125 MHz | 19.194 | 16.563 |
| R15 full decoder RTL, deterministic stalls at an assumed 125 MHz | 15.766 | 13.631 |

KHH2 uses `15 / (elapsed − TTFT)` and `16 / elapsed`, with a median over three rounds and a roughly 200 MHz head. The R15 decoder rows derive from the six prompt positions and one observed feedback position. The model charges zero host time and uses the same feedback cost for every remaining output. These estimates omit clock closure, real DDR stalls, driver scheduling and host delivery. They establish a reference for the M4 experiment. The measured KHH2 arm remains the physical incumbent. [Model rows, inputs and formulas](roofline/audit.json) · [Recalculation](roofline/roofline.py)

The target updated its Ubuntu arm64 libc6 package from 2.35-0ubuntu3.13 to 2.35-0ubuntu3.18. The native math audit on the updated board matched 1,120,927,745 expf inputs, 65,536 GELU entries and 1,048,576 RoPE words. libm code and read-only data were byte-identical across versions. libc and loader bytes changed. The KHH2 timing rows above retain their historical environment. [Scoped native math audit](staging/libc18-audit-public.json)

## Storage cleanup

The failed hybrid img01 directory's 18 remaining files matched its existing archive. Three Gen1 checkpoints matched their original hashes and were reread from a new private 72,099,840-byte host archive. After the 21 verified files were unlinked, the Gen1 image pair passed its original checksums. Immediate guest free space rose 71,954,432 bytes. Across archiving and unlinking during another build, guest free space fell 104,558,592 bytes and host free space fell 156,340,224 bytes. VM sparse-disk allocation increased 79,261,696 bytes over that window. The receipt distinguishes file allocations from filesystem-wide free space. [Cleanup measurement and recovery digests](operations/storage-cleanup.json)

## Reproduction

Run from this directory with Python 3.11 or newer.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
python3 -B roofline/roofline.py --check
```

The roofline calculator uses the prior ledger's exact nominal/stalled traces and physical KHH2 run records. Its input lookup paths were adapted to this evidence tree. The archived audit JSON reproduces byte for byte. In the architecture comparison JSON, four run directories use their portable final path components. The SHA-256 of the original report is in the peer oracle audit.

To regenerate the canonical source tar, fetch both the physical source and runtime source histories into one repository. In a worktree at `cddbf3d8994523d876bcf92058f8ebfe21b98a84`, run the command below with a fresh, extensionless output directory. The freezer checks the source and the tensor directory from the joined runtime history. A fresh archive was regenerated for this checkpoint and its digest matched the canonical value above.

```sh
python3 -B designs/gemma_decoder/fpga/kv260/freeze.py "$NEW_STAGE" \
  --source cddbf3d8994523d876bcf92058f8ebfe21b98a84
shasum -a 256 "$NEW_STAGE.tar"
```

The acceptance sources in `attention/acceptance/designs` are byte-for-byte copies from `e7444a5427713d2f72ff94158394619936f2c22c`. The two Makefiles specify Verilator, the independent numeric model, the endpoint tests and SMTBMC. A numerical rerun requires the owner's digest-pinned case data. For an independent full-top map, apply those acceptance files to a worktree at the M4 RTL revision, make the pinned tensor-manifest Git object available in the same repository, then run the mapping script in a fresh output directory. [Acceptance source hashes](attention/acceptance/lineage.json) · [Mapping entry point](attention/acceptance/designs/gemma_gqa_attention/map_full_top.py)
