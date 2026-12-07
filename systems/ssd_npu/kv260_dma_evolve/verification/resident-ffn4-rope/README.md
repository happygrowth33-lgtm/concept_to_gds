# R15 resident four-port FFN and fused RoPE

The nominal and stalled RTL replays delivered the bytes `2050617269732e` (“ Paris.”). Both retired 3,801 commands for the six-token prompt and one feedback token. The KV260 also reread all four staged input files. At this checkpoint the image allowlist is empty. The R15 physical accelerator trial has not started. Routed timing, physical rollback and hardware token rates are unmeasured.

## Source and release identity

| Artifact or run | Git revision | What the evidence establishes |
| --- | --- | --- |
| In-place FFN | `361f3f673f42620a0be78776921d2fc57393ff0e` | Gate, up and down share the projection arena across four HP ports. |
| Fused RoPE | `3f98cc6782ba7468b1ee9bbbc9ef5c0137dcf06e` | The x0 term uses fused rounding. |
| Merged RTL and nominal trace | `45165b397e5f185daa53e842737ba80e8979da01` | The v2 runtime pins this merge and the 546-word command ROM. |
| Stalled trace | `ae6d3331c0f4480ba0b29e4069c798142eb963b7` | Its only RTL change adds a guarded `FORMAL` block to the FFN pairs module. Both simulation builds omitted that define. The private audit compared all source manifests, harnesses and the compiled source lists. The changed module is in `stalled/gemma_ffn_pairs.sv`. |
| Physical freeze | `2cf813b7e2a0ae2dcc7f9c56e6829942937b95b7` | The elaboration and Yosys map use the merged RTL. The freeze binds the board wrapper, build inputs, operation masks and arena layout. |
| Runtime join | `7f8f7dfde460dcea5a2766ab5e968fec5bc9fd1f` | Joined the frozen R15 build to the four-port package introduced at `81d350e37b4363ee1f0a84d7c6053922d21d1590`. |
| Board launcher | `51906e271612e28afbca3241fa085311ee2778d3` through `fd5cdf7c79db8092e66b79de731459e6c897fae7` | The latter corrects the documented packer invocation and arena path handling. |

The geometry digest is `bb13291aa503f69fe24be08556505ad81cd58f9a994e279ba963606ed8cb65e0`. The frozen source archive digest is `49aef61d1f06221c705bef0f5b9ad36872a47e2d623a20f37a0d6f19b584e7f4` and the command ROM digest is `c5d443cf226155362ddb5c71faf1a9a590ef8e4ff3f2446bc75ad4acbe0450a4`. The archive lists 91 source members plus its checksum file. The input masks, four-port geometry, 16-byte reserved seventh arena and ROM are recorded in [profile.json](binding/profile.json) and the [freeze manifest](freeze/source-manifest.json).

The freeze and runtime have separate Git histories. Fetch both source branches into the **same repository** before rebuilding. The freezer reads the pinned model tensor directory from the runtime history. Run the freezer from a worktree at the physical revision. The output argument must name a new directory. The packaging README at the runtime revision documents the owner-provided inputs and original binding test. [Physical source](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/2cf813b7e2a0ae2dcc7f9c56e6829942937b95b7/designs/gemma_decoder/fpga/kv260) · [Runtime source](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/fd5cdf7c79db8092e66b79de731459e6c897fae7/experiments/kv260-full-runtime/resident4)

```sh
git fetch origin experiment/kv260-resident-ffn4-rope-release integration/kv260-ffn4-board-launch
git worktree add --detach "$NEW_HARDWARE_TREE" 2cf813b7e2a0ae2dcc7f9c56e6829942937b95b7
python3 "$NEW_HARDWARE_TREE/designs/gemma_decoder/fpga/kv260/freeze.py" "$NEW_STAGE" \
  --source 2cf813b7e2a0ae2dcc7f9c56e6829942937b95b7
shasum -a 256 "$NEW_STAGE.tar"
```

## Evidence boundaries

| Evidence | Result | Coverage |
| --- | --- | --- |
| RTL replay | 29,590,016 nominal cycles and 35,732,678 stalled cycles. Both observed 126 FFNs and 5,696 port records. | Verilator. Each FFN read 348,160 bytes per matrix per port. All ordered events and all 126 pairs of raw FFN inputs and outputs matched across modes after excluding elapsed cycles. |
| Native numerical cuts | 121 of 121 available position/layer pairs matched native input and output. Ten mutations were rejected. | The A53 capture omitted layer 17 at prefill positions 0–4. The native comparison excludes eight padding bytes per input. The receipt binds the private capture, index, dumps and source evidence by SHA-256. |
| Input staging | The KV260 reopened and reread 289,212,928 bytes across projections, vectors, head and RoPE. All four lengths and hashes matched. | Filesystem staging. The device remained unloaded. Readback includes flush, fsync and a fresh read to EOF. |
| Native shard checks | All 432 FFN shard comparisons matched the checkpoint. There were zero mismatches across 573,056 FFN scores and 274,176 attention scores. | Independent arithmetic replay against an existing Cortex-A53 capture. The verifier detected 12 bit flips, 288 swapped gate/up shards, all 432 rotated-port shards and all 432 legacy-offset shards. |
| Yosys mapping | 129,025 LUT1–6, 28,745 flip-flops, 250 DSP48E2, 29 RAMB36E2, 31 RAMB18E2 and zero URAM. | Full decoder RTL under `gemma_decoder_kv260`. PS and SmartConnect are excluded. Nested hierarchy counts are inclusive. Routing, timing and FPGA fit remain open. |
| Binding and board launcher | The binding regression recorded four positive checks and 19 rejected cases. The launcher exercised short, storage and held-out trace checks, stale receipts, fallback, staging and rollback decisions. | Synthetic build reports, image and driver responses. Fixture cycles and expected byte counts belong to the tests. The AArch64 runtime, driver-source and runner package digests identify provisional artifacts. Production releases and fixture programming images both count zero. |

The raw evidence is in the [paired trace receipt](stalled/receipt.json), [public trace replay](stalled/public-check.json), [board readback](staging/arena-staging-public.json), [shard checks](staging/verified-shards.json), [Yosys mapping](mapping/resource.json), [binding regression](binding/r15-binding.json) and [offline launcher results](board-launch/offline-evidence.json).

## Rechecking the evidence

Run these commands from this directory with Python 3.11 or newer. The repository's existing search and held-out oracles are reused. The fixture for the public launcher rerun carries the exact `scope` field from the original fixture receipt. This is the field the admission check reads before refusing the product. The complete original fixture receipt has SHA-256 `03097db7be31fde6d8fe8a1a8d5a57a4228745ad8b7a7ed1c4c5f5ff7f2543eb`.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B stalled/verify_public.py replay/full.csv stalled/raw/full.csv replay stalled/receipt.json
root=$(git rev-parse --show-toplevel)
python3 -B board-launch/test_board.py --fixture-product board-launch/refusal-fixture \
  --search "$root/systems/ssd_npu/gemma_board/evidence/ollama.json" \
  --heldout "$root/systems/ssd_npu/kv260_max_campaign/evidence/replay/holdout.json"
```

The public trace check reconstructs ordered retirements, per-port traffic, FFN ledgers, token delivery, reported watcher count and cycles. The original full audit also checked watcher inputs, private native cuts, source inputs and executables. Owners with the original campaign inputs can run `python3 -B stalled/validate.py "$CAMPAIGN"`. The public archive retains SHA-256 provenance for private payloads, simulator executables, provisional packages and the original process invocation. The original scorer is preserved in `stalled/frozen-score.py`. The stalled simulator exit code and stderr are in `stalled/raw/`.

The [native shard verifier](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/fd5cdf7c79db8092e66b79de731459e6c897fae7/experiments/kv260-full-runtime/resident4/verify_shards.py) accepts the owner's packed arenas, original model and captured A53 inputs.

```sh
python3 "$RUNTIME_TREE/experiments/kv260-full-runtime/resident4/verify_shards.py" \
  --arenas "$PRIVATE_ARENAS" --model "$MODEL" --index "$A53_INDEX" \
  --capture "$A53_CAPTURE" --receipt "$NEW_SHARD_RECEIPT"
```
