# SPN1 projection weight storage

SPN-01. One Linux file owns private coherent activation (1 MiB), weight (32–128 MiB, default 64), and result (256 KiB) allocations. Each must be physically contiguous, disjoint, 16-byte aligned, below 2 GiB, and identity mapped on the non-snooping HP port. Only the programming owner may enable the driver after verifying the PRG1+SPN1 image digest. The separate KHH1 head allocation is 176 MiB. The fixed projection set has 126 tensors totalling 106,536,960 bytes. Reserve 9 MiB for streaming at sizes under 102 MiB. At 102 MiB or above, admit the entire fixed projection set as resident. An allocation failure leaves the device unregistered.

SPN-02. The UAPI admits only caller addresses for copying, shapes, and opaque file-owner weight handles. It has no mmap. A child process or recipient of a transferred fd cannot use an owner's handles. Exclusive close/reopen invalidates all previous handles. Streaming replacement invalidates the preceding streamed handle even on partial copy failure. Padded bytes at the end of weights and each activation token are zeroed.

SPN-03. Poll for drained terminal status after START. Timeout quarantines all buffers, clock and MMIO until an actual terminal observation. Busy, FAULT, numerical flags or invalid byte, beat, write-response or completion counters cannot expose results. A successful SUBMIT makes one compact Q24.40 result available via read. Any new mutable ioctl revokes that result. The provider uses a private result buffer and publishes an entire successful result to its caller. Read faults may expose a prefix only of a previously successful submission.

SPN-04. The provider validates fixed tensor names, sizes and SHA256 against the pack manifest before initial use. A caller supplies immutable GGML mappings for a model lifetime. Explicit packed/GGUF staging validates bytes for each tensor, uploads residents once, and leaves misses for on-demand streaming. Every successful command records hit/miss, host weight uploads, actual padded DMA bytes in and bytes out. Split mode is opt-in and never selects a fallback. Hardware timings, board CMA availability and board accuracy remain pending physical qualification.

## Build and operation

The pinned backend source is in the adjacent PRG1 directory. From this directory run `python3 prepare_hook.py generated` to regenerate the hook and catalog. Run `nice -n 19 bash build_linux.sh` on the qualified AArch64 Linux build VM. The module uses the guest's kernel headers. Board module acceptance requires matching its kernel configuration, symbol versions and vermagic. The lightweight provider uses Linux AF_ALG SHA256 and pthreads.

The board owner first quiesces the preceding image, programs the separately hash-verified PRG1+SPN1 image, and attaches this module with `verified_spn_image=1 weight_mib=64`. The module checks four live tags before allocation. Start a new process with the optional backend library, preload `libfc_spn.so`, set `FC_PROJECTION=spn`, and enable the existing KHH1 head. Set exactly one of `FC_SPN_STAGE_GGUF` or `FC_SPN_STAGE_PACKED` to pre-stage the named file, or leave both unset to admit tensors when first observed. A host may call `fc_spn_prepare()` before timing to make pre-staging explicit. The documented hook retains the process-per-model contract. An embedding application unloads an immutable GGML model only after calling `fc_spn_reset()` with no computation in flight.

The hardware and software full-residency target uses 102 MiB for weights plus 1 MiB activation, 0.25 MiB projection results, and the 176 MiB KHH1 allocation. Platform capacity, alignment, fragmentation, other CMA consumers, and reserved head allocations determine allocation success. The 64 MiB setting gives 55 MiB of resident capacity and 9 MiB for one transient weight tensor. A stream handle survives only until the next streaming upload. No scoring or throughput projection is derived from mocked cycles.

The Linux test uses the production driver file and command handlers with in-memory coherent ranges and mocked AXI counters. From the build directory run `bash tests/run.sh MODEL MANIFEST INDEX TRACE`, then `python3 tests/summarize.py evidence`. The executable golden model computes Q24.40 for every score in the mock. Independent Python arithmetic verifies first, middle and final coordinates per captured command. The captured native FP32 outputs are not used as integer goldens. Separate RTL verification used commit `0a9cfeb`.

`python3 verify_release.py RELEASE.json` checks the board owner's immutable release manifest off-board before programming. The file identifies target `PRG1+SPN1`, frozen `rtl_commit` `0a9cfeb`, and five artifact records named `bitstream`, `overlay`, `module`, `provider`, and `backend`, each with `file` and `sha256`. Authenticating the manifest and ensuring the verified bitstream was actually programmed are board-owner steps. A Linux module cannot derive a cryptographic image identity from AXI signature registers.

## Archived Linux results

Each configuration ran the same 252 non-head projection commands from the two-graph short trace of the frozen GGUF. All three produced the same complete Q40 byte stream, SHA256 `7c0735f30e1dad88114e99df9b87fbdfc393a76b84e0054725407ef9204d8365`, across 6,777,856 output bytes and 213,900,864 input DMA bytes. Each run independently checked 756 integer outputs. A separate successful short-read recovery probe is identified in the counters and excluded from these totals.

| Bank and staging | Pre-stage host weight bytes | Command hits | Command misses | Command-time host weight bytes |
| --- | ---: | ---: | ---: | ---: |
| 64 MiB, GGUF pre-stage | 57,620,480 | 144 | 108 | 97,832,960 |
| 64 MiB, first-use admission | 0 | 72 | 180 | 155,453,440 |
| 102 MiB, packed pre-stage | 106,536,960 | 252 | 0 | 0 |

The 64 MiB allocation is the default to preserve the fixed head reservation under constrained CMA. The 102 MiB allocation is the full-residency candidate when the owner establishes sufficient low, contiguous memory. Counters in `evidence/summary.json` retain hit/miss, copy, staging and DMA metrics. The experiment has no board clock, throughput, power or delivery result. `artifacts/spn-aarch64.tgz` is the optional audited backend, provider and guest-built module. `artifacts/spn-aarch64-pre-audit.tgz` retains the earlier backend. Board qualification requires `FC_VERIFY=1` with the audited backend from frozen PRG source `6c184e4`.
