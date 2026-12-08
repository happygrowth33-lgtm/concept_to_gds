# Direct A53 K-RoPE and KV store observation

The KV260 CPU directly produced **0x3eadafff** at layer 14, prompt position 2, K channel 42, and wrote **0x356d** into the FP16 cache row. The archived Mac process produced **0x3eadb000** and **0x356e** at the same coordinate. A replay using the original A53 capture executable reproduced both the 6,314,504-byte projection stream and the graph descriptor table byte-for-byte. Its six-token prompt produced 9079 and 236761, delivering the seven bytes ` Paris.`

| Quantity | Direct board observation | Comparison |
| --- | --- | --- |
| ROPE K output at graph 0, step 576 | Six × 256 F32 words | All 1,536 equal the following SET_ROWS input at step 580. The pinned board reconstruction matches all 1,536. The Mac input differs in 214 F32 words. |
| Stored K at step 580 | Six × 256 FP16 words, native logical row indices 0–5 | All 1,536 equal rounding the measured Kcur to half. Exactly one half differs from Mac, at position 2, channel 42. |
| V projection and store at steps 577/582 | Both 1,536-word F32 arrays and the 1,536-word FP16 cache write | The producer, prior A53 projection, new packed-stream V output and live SET_ROWS input agree in every word. The FP16 stores equal rounding those values. This layer's V agrees with Mac throughout. |
| Q8 operand of output projection, step 591 | 6,528 bytes from the original callback, which quantizes the live F32 input by the installed Q8 routine | Every byte matches the pinned primary A53 stream and reconstructed board result. Mac differs at byte 2,592 only. Within position 2 this is byte 416, channel 390, block 12, element 6. The code is 46 on A53 and 45 on Mac, with the same 0x214e half scale. |

The full board reconstruction reproduces all measured Kcur, stored K and packed Q8 values. Changing only K-RoPE contraction in the Mac reconstruction reproduces all stored K words and all packed Q8 bytes, while eight Kcur F32 words still differ from the actual board. The attention F32 values shown in the receipt are reconstructed. The 2,816 later V differences belong to the existing cross-host comparison. This observation directly tests one layer and one Q8 divergence. It does not establish a unique numerical cause for every later word.

## Acquisition identity

During the coordinated untimed CPU-only slot, the board was running kernel `5.15.0-1070-xilinx-zynqmp`. The complete invocation ran from 02:53:51 to 02:54:15 UTC on December 8, 2026. The process used the original installed `nativeffn` executable (SHA-256 beginning `ff573ad6`), four runtime workers and the KHH1 CPU libraries, with KHH/PFL disabled. The program bytes and runtime libraries were left intact. GNU GDB 12.1 used one hardware execute breakpoint, selected four completed graph-0 callbacks, read memory and detached its breakpoint before continuing to program exit. A small standalone header-layout probe established the tensor ABI. The original executable has a gather tap and lacks a SET_ROWS tap. No new target software dependencies or elevated privileges were required.

The receipt binds the client, model, header and DSOs to SHA-256s. It records actual mapped KHH1 libraries, libc and libm. These four model-runtime DSO digests also match the pre-existing A53 Flash acquisition manifest. The earlier primary projection capture preserved the client and output hashes but did not supply a process-mapping transcript. The receipt establishes the current mapping and exact output identity. The Mac SET_ROWS evidence remains available as a separate host reference.

## Replay

* For integrity checking using only public files, run `python3 check_receipt.py`.
* For numeric replay on the original analysis host, run `python3 verify.py /absolute/campaign /absolute/private-capture /absolute/new-receipt.json`. It rebuilds the pinned AGY reference in a temporary directory and compares against the saved A53 observer reads. The private directory is the local `board/r34-native-kv/private` under the campaign. It contains the bounded raw capture, original tool receipt and no model weights.
* To repeat the board acquisition in a separately coordinated CPU-only slot, copy acquire.sh, layout.cpp and native_tap.py to a fresh private output directory on the target. From there run `bash acquire.sh ORIGINAL_CAPTURE KHH1_RUNTIME MODEL_GGUF PINNED_INCLUDE_DIR >run.stdout`. Run projection.py in that directory to extract steps 577 and 591 from the original packed stream. Retain the actual mapped DSO digests from paths in mapped-files.txt as mapped.sha256 for the numeric verifier. This fixture uses the original fixed text, six prompt IDs, context 256, batch 128 and two greedy outputs. The observation has no throughput measurement.

## Capture provenance and intervention limits

The direct A53 replay re-created original receipt SHA-256 `195fe0b658b8c773ed0332fd7912febc7025415763f865679a7f09ce0ce015f0` from the bounded private inputs. Original local source revision `4b9c49fdc886839e7720cd06afd57d3b062451eb` includes a boot identifier. This public sibling removes that field from the receipt and acquisition description. The numeric verifier hashes the full regenerated receipt before removing the field. The archived measurements and comparisons are identical.

| Capture | Projection stream SHA-256 | Reproduction documentation |
| --- | --- | --- |
| Primary KV260 Cortex-A53 Linux | `395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2` | This directory contains the untimed acquisition and scoring sources. The observer reads four completed graph callbacks of the original acquisition binary. |
| Separate macOS arm64 SET_ROWS | `bdaaa33e87b7cd50a0f44d4a8efc0652e02390083e2df53a12015f346b63945c` | The optional `FC_CAPTURE_KV_STORE` callback saves input rows, indices and stored FP16 rows. [Callback source](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/6b378c5e8dc53414f14e3867ad36956821148481/experiments/kv260-full-runtime/capture_nodes.inc) and [capture build and prompt](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/6b378c5e8dc53414f14e3867ad36956821148481/experiments/kv260-full-runtime/README.md). |

Both streams bind to graph table SHA-256 `e971fb0cbc7cc6bc81d13a67882570839b41542b343dfb395e3dcd14d4b9531e`. The private replay checked both streams at their recorded hashes. Both produced the same two greedy token IDs. [Original cross-capture schedule receipt](../prefill-schedule/evidence/receipt.json)

The all-board offline recipe matched all 1,536 directly observed Kcur FP32 words, 1,536 stored K FP16 words and 6,528 packed projection-input bytes. Changing only the K-RoPE contraction in the Mac recipe left eight FP32 differences and zero differences after FP16 storage or Q8 packing. The K-only intervention therefore suffices for the measured layer-14 packed endpoint. The cross-capture inspection also counted 2,816 differing V words among 32,256 at 11 later position/layer pairs. The tests have no individual downstream interventions on the FFN, subsequent cache entries or later attention layers that establish the cause of each of those 2,816 values. The intervening attention FP32 values come from the offline model. [Cross-host reconstruction source and replay requirements](reconstruction/README.md)
