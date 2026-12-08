# R25 resident decoder with HP0 read lines

**The selected physical candidate is `resident-ffn4-rope-m4-img03`.** It uses the two-line HP0 transport that completed all four R19 simulation cells at RTL commit `692b0fa99a6774530a119c5d3be207e87f4090b2`. The new physical source is `cb952992c6248db7253c5cc91efaf6c4eefbde1d`. At the 00:45 UTC checkpoint on 8 December 2026, the img03 controller was queued behind the live hybrid build. It had produced zero physical outputs. Fit, timing, power and application throughput remain unmeasured for img03. [Queue cutoff](freeze/queue-cutoff.json) · [Canonical physical source](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/cb952992c6248db7253c5cc91efaf6c4eefbde1d/designs/gemma_decoder/fpga/kv260)

## Why this RTL entered the queue

In R19, the two-line design reduced the single feedback call from 6,514,094 to 6,441,248 simulated clocks at 1/1 and from 8,992,910 to 7,042,484 at 24/12. It returned identical tokens and matched all 121 available native FFN capture pairs. The 24/12 setting is a synthetic first-response latency. The optional area-reduced child remains a separate experiment. The previous R18 resident controller was retired before its guest job launched, and its input manifest was superseded before programming. [Four matched simulations](../hp0-readline-r19/README.md) · [R18 input supersession](staging/superseded-r18-img02.json)

The img03 freeze reproduces archive SHA-256 `0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec`. All 78 hashed R19 compilation inputs matched the corresponding frozen bytes, covering 77 distinct members because two source paths share an identical include. Of 78 staged RTL, ROM and include files compared to R18, the four changes were the decoder, board-level decoder, system and tensor AXI transport. The real physical top elaborated with `READ_LINES=1` at each of the three hierarchy levels and a 32 × 128-bit store. Disabling the transport in the board wrapper failed the smoke test. Port direction, width and missing-port mutations were also rejected. [Replay input mapping](freeze/replay-inputs.json) · [Positive and negative checks](freeze/preflight.json) · [Real-top smoke](freeze/smoke.json)

## Runtime and inputs

Runtime commit `fb0f575b4d5653fdb16fe3d0f7f4a8cb96942d2e` binds package version 4 to geometry `482648fbe38d845091225d5c99dda747f7bc29d72afc26e60ddd7846ce6dcadc`. The offline regression hashed 93 archive members and rejected 32 test cases. The kernel module built for 5.15.0-1070-xilinx-zynqmp. The public fixture has zero programming images and zero approved releases. Its synthetic reports exercise the admission code. Production review requires a completed originating build. [v4 binding](binding/r25-binding.json) · [Package and file digests](binding/r25-package.json) · [Read-line hierarchy and control tests](binding/read-lines-r25.json) · [Runtime source](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/fb0f575b4d5653fdb16fe3d0f7f4a8cb96942d2e/experiments/kv260-full-runtime/resident4)

The board reread four pre-existing immutable arena files totaling **289,212,928 bytes**. Manifest publication transferred zero weight bytes. All 432 checkpoint shards matched. The independent projection scores matched across 573,056 FFN and 274,176 attention-projection outputs. Twelve bit flips and three address/layout substitutions were detected. Manifest SHA-256 is `8dc9c21aa643033e103eff8d2d28511b9172cdbf2d1b7ba82edc505fae448418`. This board operation measured input integrity. [Board input receipt](staging/arena-staging-r25-img03-public.json) · [Shard audit](staging/verified-shards.json)

## Formal and simulation evidence

| Scope | Result |
| --- | --- |
| Selected 128-bit HP0 read-line transport | Base case and temporal induction passed at depth 4. Five 4-bit covers reached steps 3, 20, 22, 22 and 39. The narrow 60-step BMC was incomplete. |
| Eleven mutated narrow transports | Two reachable formal failures. Nine alternative proofs returned UNKNOWN. Independent directed simulation detected all eleven, including three detected only after extending the frozen R19 stimulus. R19's earlier seven directed mutations are a separate suite. |
| Proposed write coalescer | Depth-4 induction passed. An independent simulation exhibited 64 stalled transfer opportunities when AWREADY depended on WVALID. Integration and physical timing remain open. |
| Proposed dual-clock head bridge | Depth-6 induction with resets inactive and a step-27 cover. Six of seven mutated bridges failed the 34-step bounded check. One survived that bound. Standalone simulations exercised coordinated reset at two clock ratios. Independent reset and placed 200 MHz timing remain open. |

Only the HP0 read-line transport is part of img03. The archived logs, source hashes, mutation classifications, executable benches and complete assumptions are retained. The two public simulation rechecks reproduced their original receipts byte for byte. [Formal audit and reproduction](formal/README.md)

## Hybrid checkpoint cleanup

The detached host cleanup worker held its exclusive lock while the hybrid was active. The gate owner runs a separate observer that verifies the host DCP archives and clears source-container consumers. At 00:43:46 UTC, host available space was **8,286,875,648 bytes** and guest available space was **14,208,602,112 bytes**. The sparse VM disk occupied 52,348,956,672 host bytes. Zero checkpoint bytes were archived or freed at this cutoff. The three eligible outputs are `synthesized.dcp`, `placed.dcp` and `routed.dcp` from the hybrid img02 build.

The worker requires successful terminal status and compares all 16 origin image/report hashes with the host copies before exporting the DCPs. It verifies all three source/host lengths and digests, waits for the independent gate owner to bind those receipts and clear consumers, and checks current file identities and handles immediately before the three exact unlinks. A build failure preserves the guest diagnostics. Private before/after receipts distinguish host archive allocation, guest free space and host sparse-disk allocation. The hygiene worker runs independently of the physical queue. [Cutoff and guards](operations/cleanup-cutoff.json) · [Mocked gate controls](operations/cleanup-controls.json)

## Reproduction

Run these commands from this directory with Python 3.11 or newer.

```sh
shasum -a 256 -c SHA256SUMS
python3 -B verify.py
```

To regenerate the source tar, use the physical source commit above and make the tensor-manifest Git object from the joined runtime history available in that checkout. Run `python3 -B designs/gemma_decoder/fpga/kv260/freeze.py NEW_STAGE --source cb952992c6248db7253c5cc91efaf6c4eefbde1d` with a fresh extensionless path. Run `python3 -B verify.py --archive NEW_STAGE.tar` from this evidence directory. The publication check re-froze the source and verified every member of the resulting tar. The launcher identifiers and machine-specific path text were removed from the public queue and binding reports. Original digests are retained. [Binding file lineage](binding/lineage.json) · [Frozen source hashes](freeze/source-files.sha256)
