# Physical head and FFN on one KV260 image

Both arms ran the same resident Gemma 3 270M Q8_0 on the same board, combined firmware and pinned four-thread client. KHH1 at 200 MHz supplied every output head. The FFN arm additionally calculated the prefill gate/up projections of layer zero on the 125 MHz PFL1, returning both tensors to the model. All other FFN layers, the down projection, GEGLU and attention remained in software.

| Measured quantity | Head only | Head plus prefill FFN |
| --- | ---: | ---: |
| Median delivered output tokens/s, 3 rounds | 3.424810 | 3.431380 |
| Six-position median prefill, seconds | 0.742284 | 0.738248 |
| 28-position median prefill, seconds | 2.261657 | 2.445573 |

Round-by-round matched changes were +0.19183%, −0.13162%, and −0.14298%. Median paired change **−0.13162%**. Dividing the two separately computed median rates gives +0.19183%. The campaign's target of at least +3% median paired gain and positive gain in every round was missed. This hardware image operated successfully; retain it as an experimental implementation.

Each short prefill transfers 2,789,408 input bytes and 196,608 result bytes. The 28-position prefill needs four launches and 917,504 result bytes or 229,376 register reads. Its median across requests was 697,893 fabric cycles and 55.20 ms of host-measured result readback. Fabric cycles count only kernel work. CPU scheduling, command submission, blocking time and result conversion also contribute to the observed request. The [per-phase data](phases.json) and [three paired rounds](../review/antigravity/physical-combo-timing.json) retain these boundaries.

The pinned [acquisition code](acquire.py) ran one short qualification before 12 timed search cases, two additional native-checked qualifications afterward, and an untimed held-out matched pair. This differs from the earlier plan that placed all three qualification runs first. Every qualification compares all device results to native Q40 expectations. The small [short](q40-short.json) and [storage](q40-storage.json) trace receipts independently re-evaluate 139,264 words read back from actual PL. Model weights and tensor traces stay local. Each archived `.stderr` contains only the typed numeric hardware and native-path event rows consumed by the checker; all other application output was omitted. No rail energy was sampled during these measured requests. [Starter restoration and both engines’ quiescent state](../review/claude/board-restore.json).

The source-bound independent checker reproduces the [complete cohort](independent.json) on the filtered archive. It enforces identical pinned worker settings, native output JSON equality and zero output-head fallback. The held-out prompt provided 19 positions and another [77,824 exact hardware results](../review/acceptance/physical-holdout-trace.json), for a total of 217,088 across all three raw captures. The four directed device fixtures and five rejected malformed descriptors have [separate evidence](../review/acceptance/physical-fixture.json).

The [runtime files](runtime/SHA256SUMS) contain the source release and ARM binaries. All six library/client members of the runtime archive match the physical run manifest. The actual affinity client in `runtime/affinity.tgz` matches its own manifest digest. The [PFL driver source](runtime/driver/README.md) builds the required module for the board kernel; the loaded module SHA is pinned in the [run manifest](model/manifest.json). The earlier KHH kernel userspace component and loadable module are pinned there as well.

From a checkout of this evidence branch, reproduce the complete independent cohort report with

```sh
cd systems/ssd_npu/kv260_live_ffn
python3 review/acceptance/check_run.py combined/model ../gemma_board/evidence/ollama.json ../kv260_max_campaign/evidence/replay/holdout.json \
  --firmware-sha 3d36ca6e0d4d78013b3a5eee3b2548a3786541210d7ef5604be30dbc434454b6 \
  --pfl-reference-hz 99999999 > /tmp/kv260-combined-replay.json
cmp combined/independent.json /tmp/kv260-combined-replay.json
(cd hardware/img02/package && shasum -a 256 -c SHA256SUMS)
```

The optional same-image [operator replay](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/9e4d69e5f9516830e830002941e50f6f270a0aef/systems/ssd_npu/gemma_bulk/live_prefill) records the deployment scripts and hashes on the native board.
