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
