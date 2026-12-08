# Runtime port for the four-port in-place FFN decoder (`gde1-ffn4`)

The archived version 2 covers merged hardware source `45165b397e5f185daa53e842737ba80e8979da01` and frozen physical source `2cf813b7e2a0ae2dcc7f9c56e6829942937b95b7`. The original version-1 runtime and its archived results were built at runtime commit `81d350e37b4363ee1f0a84d7c6053922d21d1590` for RTL `361f3f6`. The application contract is unchanged from `../resident/spec.md` (RES-1 to RES-4). This document adds what the new geometry requires.

## R25 M4 HP0 read-line release

Package version 4 binds the complete READ_LINES=1 decoder at `692b0fa99a6774530a119c5d3be207e87f4090b2`. The host uses ABI 2, the 546-word command ROM and the same immutable input bytes. Each contained read miss on the local HP0 path may fetch 16 aligned 128-bit beats into a two-entry buffer. Partial arena boundaries use one beat. Invalidation and error behavior are specified in the hardware's RL-1 to RL-5 contract.

| ID | Acceptance rule |
| --- | --- |
| R25-1 | Bind the R25 hardware and physical source, archive, source manifest, runtime geometry, unique firmware name and review schema. Reject previously packaged FFN4 images and manifests including img02. |
| R25-2 | Elaborate the actual archived board adapter, decoder, system and transport. Assert READ_LINES=1 through the hierarchy. Exercise containment, 4 KiB burst boundaries, fault and invalidation behavior against the staged RTL. |
| R25-3 | Reproduce the independent post-route, clock, source-origin and image gates. The new kernel's release table starts empty and requires an independently reviewed img03 bitstream. |

The physical revision is `cb952992c6248db7253c5cc91efaf6c4eefbde1d`, archive SHA-256 `0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec`, geometry `482648fbe38d845091225d5c99dda747f7bc29d72afc26e60ddd7846ce6dcadc`. BTF generation was skipped because the unprivileged AArch64 build lacked vmlinux. The module linked against Ubuntu 5.15.0-1070-xilinx-zynqmp headers. The module contains zero approved image hashes.

| Requirement | Evidence |
| --- | --- |
| R25-1 | `evidence/r25-binding.json`, `evidence/rom-source-r25.json` and `evidence/r25-package.json` bind the frozen source and reject all three archived alternatives. |
| R25-2 | `evidence/read-lines-r25.json` records the actual archive-based Icarus parameter chain, 272 fill bursts, four single-beat misses and 11,024 scheduler containment probes. The transport bench checks every issued burst against a 4 KiB boundary. Unrelated board children are omitted only in the parameter probe. |
| R25-3 | `evidence/runtime-r25.log`, `evidence/native-r25.log`, `evidence/board-r25.log`, `evidence/board-module-r25.log`. The host suite exercises the real release gates on synthetic post-route files. Board execution and production timing still require the genuine physical receipt and separately admitted image. |

## Historical R18 four-lane M4 contract

Package version 3 targets full decoder RTL `29b79f25c8cfccabf56875ad9622e35e278cac34`. The functional contract and board-facing interfaces match version 2. Only the internal attention scheduling and release identity change. The frozen workload and measured equivalence are tracked by the full-decoder verification owner.

| ID | Acceptance rule |
| --- | --- |
| R18-1 | Bind the full decoder commit, physical commit, whole input tar, M4 parameters, source digests, command ROM and arena geometry. Regenerate the namespaced attention RTL and include bytes from the Git object. Reject the former physical archive. |
| R18-2 | Keep the independent R15-2 post-route, port, clock, ROM, payload and origin checks. Production rejects fixture markers in supplementary reports as well as the image. Version 3 starts with an empty approved-image table. |
| R18-3 | Preserve ABI 2 and the 546-word deck. Reject the v2 overlay and device geometry even if all CSRs, ROM, and arena sizes match. Before programming, require the reviewed module to name the running kernel, geometry and selected image. |
| R18-4 | The four checked immutable inputs total 289,212,928 bytes. Accept a freshly bound v3 manifest referencing identical files. Resolve relative filenames from that manifest. |

The canonical physical source is `cddbf3d8994523d876bcf92058f8ebfe21b98a84`. The source archive is `824a866efe8cecdf4fd559e930e0e135320a32f41e5a642b49557b9da05b9e3f`. The runtime, kernel and module gate share geometry `1104d75e7e280566fa5beb4e93bcba52399a430ed9ba720daf8ff6149abf7aa8`.

| Req | Recorded verification |
| --- | --- |
| R18-1, R18-2 | `evidence/r18-binding.json` covers 93 members, regenerated GQA, substituted sources, former v2 and img01 archives, isolated fixture markers outside the image, failed physical gates and swapped payloads. A second CLI invocation from an unrelated working directory reproduced the same fixture manifest. `evidence/rom-source-r18.json` covers all eight pinned source digests and the independently recompiled ROM. |
| R18-3 | `evidence/board-module-r18.log` records a W=1 AArch64 module build using downloaded Ubuntu headers for the board ABI 5.15.0-1070-xilinx-zynqmp. The module contains this geometry and zero image rows. BTF generation was skipped because the build host lacks the kernel vmlinux. `evidence/board-r18.log` covers kernel and geometry mismatch, empty approval, and the rollback drill with device operations mocked. |
| R18-3, R18-4 | `evidence/native-r18.log` covers rejection of the actual v2 fixture image digest and overlay geometry, along with four pinned inputs in 277 simulated uploads. `evidence/runtime-r18.log` records the runtime tests and control CSRs exercised in RTL simulation. |
| R18-4 | The img02 target input receipt digest `3bbce0876e4db69a2ce2f74c1cd8495a2fdebf5769fcf0ce1eea8965cd98f339` records the fresh manifest and in-place file readback. |

`evidence/r18-package.json` pins the offline userspace and kernel source archives. The current fixture emits no programming payload. Production inspection still requires a successful img02 route, origin record and independent review. Any approved image will require a regenerated driver module. Physical tokens, actual kernel insertion, rollback and performance require the board trial.

## Earlier transition from HP2 to the four-port FFN

- Op17 reads gate and up from `src1` (adjacent in the projection arena) and down from `src2`. Each matrix is read as four equal consecutive row shards of 348,160 bytes, one per HP port.
- Region seven shrinks from 75,202,560 bytes to 16 reserved bytes that no command addresses.
- The ROM changes (18 descriptors). Device ID, profile ID `0x01080007`, operation mask `0x00035ffe`, the 542/545 retirement counts and the control RTL do not.

## Requirements

| ID | Requirement |
| --- | --- |
| R4-1 | One immutable manifest (`profile.json`) pins the hardware commit, ROM digest, tensor directory, arena table and Linux interface. One geometry digest covers all of them. The driver header, the CMA plan and the runtime derive from it and are checked against it. |
| R4-2 | The ROM is the byte-identical output of the hardware owner's compiler at the pinned commit. An audit that shares no code with that compiler confirms that no descriptor addresses region seven, that every weight descriptor addresses the tensor its layer and shape require, and that the projection arena is read exactly once in place. |
| R4-3 | The packed projection arena, at the ROM's addresses and cut into the four per-port shards, reproduces native Cortex-A53 scores bit for bit. A flipped weight bit in any port's shard and each plausible mis-addressing is detected. |
| R4-4 | Neither package accepts the other's ROM, arena manifest, device report or kernel interface, although they share the profile ID. The HP2 package's files are unchanged. |
| R4-5 | The driver approves an image only when the overlay names a released bitstream digest and this package's ROM and geometry digests. The released list is generated from `release-allowlist.json`, which is empty. An entry needs a verifier other than the builder and evidence bound to this ROM, commit and geometry. There is no module parameter or userspace override. |
| R4-6 | Physical mode fails closed. An absent, unapproved or mismatched device is refused before any arena is staged. A mid-request fault ends the request with no result object. No CPU arithmetic is available in physical mode. |
| R4-7 | Arena seven is kernel-owned, zeroed, one page, and unloadable. The read-only arenas are 1, 2, 3 and 6 (mask `0x4e`). Arenas are reserved largest first. |
| R4-8 | The contiguous-memory requirement is derived from the exact arena sizes and page rounding, and compared with board measurements without extrapolation. |

## R15 release verification

| ID | Evidence and acceptance rule |
| --- | --- |
| R15-1 | The SHA-256 of the whole source tar must equal `49aef61d1f06221c705bef0f5b9ad36872a47e2d623a20f37a0d6f19b584e7f4`. The controller and remote source checks must cover the exact frozen file list. Every directly compiled design source must equal the merged Git blob. |
| R15-2 | Successful route, clean DRC, positive setup/hold/pulse widths, complete generated ports and 125 MHz clock, native ROM reads, exact Bootgen word swap and a separately obtained origin digest set are mandatory. Reports and the programmable image must reproduce the independently reviewed receipt. |
| R15-3 | The generated DTBO and kernel must share the reviewed programming hash, the command ROM and the version-2 geometry. A synthetic run must emit zero programming images and an empty table. |

`evidence/r15-binding.json` covers the exact frozen archive and fixture negatives. `evidence/rom-source-r15.json` records the regenerated ROM and four pinned merged sources. `evidence/native-r15.log` records actual register-double testing of the merged-profile driver. The production source table remains empty. No target measurements are attributed to this release.

## Version-1 measurements

Every item below is offline: host tests, RTL simulation of control logic, or AArch64 compilation in the Linux guest. None is a board result.

| Evidence | Result | Requirement |
| --- | --- | --- |
| `evidence/rom-source.json` | Recompiling at `361f3f6` gives byte-identical `deck.hex` and `deck.vh`; three hardware sources match their pinned digests. | R4-1, R4-2 |
| `evidence/rom-audit.json` | 546 entries, scheduled mask `0x35f3e`, 0 region-seven references, 126 projection tensors covering 106,536,960 bytes exactly once, 18 FFN descriptors, 163 coefficient descriptors. | R4-2 |
| `evidence/shards.json` | 432 shard reads equal the checkpoint bytes. 573,056 FFN row scores (18 layers, 121 captured positions, three matrices, four ports) and 274,176 attention-projection scores match the A53 capture with 0 mismatches. All 106,536,960 arena bytes are scored. 12 of 12 single-bit flips detected. Swapped gate/up, rotated ports and HP2 fused offsets each fail. The 54 matrices of the HP2 fused copy equal the in-place bytes. | R4-3 |
| `evidence/arm-build.json` | The same oracle built for AArch64 (no fused multiply-add emitted) gives 847,232 scores, 0 mismatches. | R4-3 |
| `test_runtime.py` (21 tests) | Cross-loading refused in both directions; every INFO field binding, including `approved`, geometry digest and ROM digest; HP2 files match their receipts; ioctl numbers, node and compatible string disjoint; allowlist empty and generated headers current; binding rules. | R4-1, R4-4, R4-5, R4-6 |
| `evidence/native-double.log` | Production command, staging and approval code under ASan/UBSan with a register double: empty table approves nothing; with a synthetic one-entry table, approval needs image, ROM and geometry digests together; 4 arenas, 289,212,928 bytes in 277 chunks; arena seven unloadable and zero; 397,836,288 page-rounded bytes reserved largest first; all legacy protocol negatives. | R4-5, R4-6, R4-7 |
| `evidence/csr-discovery.log` | Control RTL at `361f3f6` reports profile `01080007`, mask `00035ffe`, 542/545, idle. These equal the HP2 image's values. | R4-4 |
| `evidence/descriptor-replay.json` | Both frozen prompts walk the four-port ROM to the 16 reference token IDs and bytes (CPU numerics). The scheduler RTL at `361f3f6` issues and retires 11,431 and 23,355 commands with 0 stale. | R4-2 |
| `evidence/physical-negative.json` | Real CLI in physical mode on the Mac and on AArch64 Linux: exit 1, one `failed` record, 0 tokens, no result object. | R4-6 |
| `evidence/arm-build.json`, `evidence/arm-module-build.log` | `gde1_ffn4.ko` builds with `W=1` and no warnings against the guest's 5.15.0-198 AArch64 headers; no module parameters. The bundle unpacks and verifies on AArch64 Linux; the vocabulary-only library tokenizes the reference prompt and rejects CPU math. | R4-5, R4-6 |
| `evidence/cma.json` | See below. | R4-8 |
| `evidence/legacy-regression.log` | The HP2 package's unit tests, driver double and CSR discovery still pass. | R4-4 |

## Contiguous memory

Derived from the arena table with 4 KiB pages, one `dma_alloc_coherent` per arena, all held at once:

| Arena | Bytes | Page-rounded |
| --- | ---: | ---: |
| 3 head | 178,257,920 | 178,257,920 |
| 5 cache | 108,527,616 | 108,527,616 |
| 1 projections | 106,536,960 | 106,536,960 |
| 6 rope | 4,194,304 | 4,194,304 |
| 2 vectors | 223,744 | 225,280 |
| 4 scratch | 90,112 | 90,112 |
| 7 reserved | 16 | 4,096 |
| **Total** | **397,830,672** | **397,836,288** (379.4 MiB) |

The largest contiguous allocation is the head: 178,257,920 bytes (170 MiB). Three runs exceed 100 MiB. The HP2 package needs 473,034,752 bytes, so this package saves 75,198,464.

Board measurements (commit `7f90384`, starter image, kernel 5.15.0-1070-xilinx-zynqmp, userspace allocation from `/dev/dma_heap/reserved`): `CmaTotal` 1,048,576,000 bytes; 367,628,288 bytes held at once at most; largest single run 184,549,376 bytes; second largest 67,108,864 bytes.

**The existing physical evidence does not suffice.** It covers the pool size (the plan is 37.9% of it) and a single run larger than the head. It does not cover the total, which exceeds the largest demonstrated hold by 30,208,000 bytes; three runs over 100 MiB together; physical addresses below 2 GiB; or the driver's own 31-bit `dma_alloc_coherent` path. `cma_plan_probe.c` measures the first three on the board. Only the driver on a released image measures the fourth.

## Historical version-1 scope and open gaps

1. **No bitstream.** Synthesis, timing, routing, MMIO, DMA and inference on the four-port image are all outstanding. End-to-end board inference is reserved for the coordinator.
2. **Identity is not measurable through the CSRs.** The two images report identical values. Approval therefore rests on the overlay and a trusted loader. Recommended to the hardware owner: expose arena seven's size or a ROM digest in the control block. That changes the control RTL and needs a new pin here.
3. **Board-side integration is unwritten**: the overlay with the `-ffn4-1.0` compatible string and three digest properties, and the loader that guarantees the programmed image is the one named.
4. **Target-kernel build not done.** The module compiled against guest headers only. The board owner builds `gde1-ffn4-target-source.tgz` on the KV260 as for the HP2 driver. The module has never been inserted.
5. **CMA plan unmeasured** (above).
6. **Oracle coverage.** The A53 capture has one six-token prefill and one decode step. GEGLU, RMS, RoPE, attention and the head are the hardware owner's verification scope and are not re-checked here. The down matrix is scored with the captured hidden activation.
7. **`libresident.so` was not rebuilt.** The bundle reuses the HP2 package's AArch64 binary (`f0d2087c…`), which comes from the same `reference.cpp`.
8. **Later hardware revisions.** `integration/kv260-ffn4-rope-fusion` exists. If it changes the ROM, the arena table or these sources, it needs a new package version; this one will refuse it.
9. "Bank packing" was taken to mean the packed arena files the device reads. If it names a different per-port weight layout, that layout is not in `361f3f6` and is not covered.

## Reproduce the version-1 offline workflow

From `experiments/kv260-full-runtime/resident4`, with `DATA` the private data directory:

```sh
python3 pack_arenas.py SEGMENT_DIR BOARD_TABLE_DIR DATA/private
./check.sh DATA/private/arenas.json MODEL.gguf A53/short.index.json A53/short.proj.bin [HP2/fused.bin]
python3 qualify.py --model MODEL.gguf --library LIBRESIDENT --prompts ../../../systems/ssd_npu/gemma_board/prompts.json \
    --output NEW_DIR --receipt evidence/descriptor-replay.json
python3 package_arm.py --library libresident-arm.so --companions gde1-native-arm-runtime.tgz \
    --out DATA/package/gde1-ffn4-arm-runtime.tgz --driver-out DATA/package/gde1-ffn4-target-source.tgz --receipt evidence/package.json
# AArch64 Linux, unprivileged:
nice -n 19 make -j1 -C /lib/modules/$(uname -r)/build M="$PWD" W=1 modules
gcc -std=gnu11 -O2 -ffp-contract=off -Wall -Wextra -Werror shard_oracle.c -o shard_oracle
gcc -std=gnu11 -O2 -Wall -Wextra -Werror cma_plan_probe.c -o cma_plan_probe   # run on the board by its owner, as root
```
