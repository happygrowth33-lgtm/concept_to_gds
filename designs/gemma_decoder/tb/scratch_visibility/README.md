# Scalar img03 scratch visibility and first-error feasibility

**Reject the R42 shadow-only aperture and aggregate DDR writeback for a transparent img03 release.** The user ABI treats arena 4 as private. A 64 KiB copy on each TOKEN is unnecessary. The hardware acceptance suite also checks intermediate DDR data at descriptor retirement, and the device must propagate a failed write before admitting the dependent descriptor. A bounded real scheduler replay demonstrates both differences. A strict write-through observation preserved every checked value, error, fence and retirement timing while saving **zero clocks**. [Scheduler results](scheduler.json) · [R42 shared SRAM replay](../common_scratch/README.md)

## Who can observe scratch

| Lifecycle boundary | Actual access and required behavior |
|---|---|
| Open and load | The misc device is exclusive. A new writable open requires a quiescent engine. A quiescent open frees any retained prior DMA allocations. The first load reserves all seven coherent arenas, validates disjoint low physical ranges and zeroes the mutable ones. LOAD accepts only immutable arenas 1/2/3/6. The file interface has INFO, QUIET, LOAD, BEGIN and TOKEN. Its file operations expose neither buffer readback nor mmap. |
| BEGIN and rebind | Under the device mutex, BEGIN writes and reads back all seven DMA bases, consumes the new epoch, issues a DMA write barrier, then rings the doorbell. The scheduler validates the ranges and begins the cache generation. Successive BEGINs in one allocation do not cause another zero-fill. A shadow would need a reliable binding identity even if a later allocation reused the same physical address. |
| TOKEN and gather | The driver polls status and the DRAINED/PUBLISHED fence. It then applies a DMA read barrier, checks retirement counters and reads the gathered ID from RESULT_ID. Userspace receives counters and the token. Op14 must still commit a four-byte little-endian write to scratch+0x15000 in external DDR and see its successful B before retiring. |
| Timeout, failed command, close and removal | The driver poisons the file after timeout, a failed completion/validation, or failure returning the accepted command result to userspace. It does not allow a poisoned file to submit a replacement BEGIN. Close frees allocations only when the device is quiet. Otherwise it retains them. Removal waits for the file and the DMA fence before freeing them. The hardware separately rejects a token after an endpoint fault until a new valid BEGIN. |
| Reset | There is no driver reset or scratch-flush ioctl. The RTL synchronous reset invalidates the scheduler/endpoint context and local read cache. Its reset contract couples outstanding AXI retirement to fabric reset or prior drain. Internal state must never become visible under a new binding before valid initialization or ownership. A CPU `dma_rmb()` cannot flush PL-local dirty data. |
| Hardware verification and ownership | RES-2 makes scratch private device state; GDEC-3 requires quiescent matching retirement before a consumer. RL-3 discards the local read-line tags when the descriptor or owner changes. AE-3 and AE-4 require 256 acknowledged output writes and compare stored DDR. The full-system harness directly compares model DDR words for watched PCs 1–5 on selected inputs. PC3 overwrites the same slot PC1 produced. Observing only final TOKEN or close loses PC1's required value. |

These are distinct application, endpoint and verification boundaries. The Linux ABI does not guarantee general concurrent raw-CMA inspection. The exact reference uses a concrete DDR observer and checks fault-side bytes and actual responses. Moving qualification to a logical SRAM observer would be an explicit next-generation contract decision. [Pinned resident4 driver](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/131e681cce38697883614c8743e5d9053ddfdd52/experiments/kv260-full-runtime/resident4/driver) · [Application requirements](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/131e681cce38697883614c8743e5d9053ddfdd52/experiments/kv260-full-runtime/resident/spec.md) · [Local cache requirements](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/692b0fa99a6774530a119c5d3be207e87f4090b2/designs/gemma_decoder/tb/readline/spec.md) · [Attention DDR acceptance](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/692b0fa99a6774530a119c5d3be207e87f4090b2/designs/gemma_attention_endpoint/spec.md) · [Gather contract](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/692b0fa99a6774530a119c5d3be207e87f4090b2/designs/gemma_resident_head/spec.md)

## Bounded source-matched replay

The Icarus test runs the original img03 scheduler, full command ROM, move endpoint, tensor mover and READ_LINES=1 transport. Real BEGIN and op2 run through their natural interfaces. The harness stops at the next PC issue or observes scheduler error, rejection of a subsequent token and successful re-BEGIN with a changed scratch base. The SRAM-only path uses the R42 RTL target. The strict write-through reference snoops each successful external B to update a shadow while forwarding the original transaction. This observation model tests the cost of retaining the real acknowledgment, without adding routing delay. Physical clocks, RAM arbitration and other decoder endpoints lie outside the bench. [Testbench](visibility_tb.sv) · [Archive pins and private fixture preparation](run.py)

The three cases use row 2, held-out storage-feedback row 577, and the final legal vocabulary row 262143 with a valid scratch base displaced by 16 B. All 640 FP32 elements per case are computed independently from the pinned native Q8 weights. For row 2 the independent oracle also equals the existing native watch file. The DDR model returns first read data 24 clocks after AR and B 12 clocks after the later AW/W. A failed write in this model leaves DDR unchanged. The table measures accepted op2 issue to accepted op2 retirement on the same 8 ns clock.

| Test | Direct DDR | R42 SRAM only | Strict DDR write-through |
|---|---:|---:|---:|
| Row 2 success, clocks | 3,250 | 1,650 | 3,250 |
| Row 577 success, clocks | 3,290 | 1,690 | 3,290 |
| Row 262143 success, clocks | 3,250 | 1,650 | 3,250 |
| Row 2, fail seventh external write | PC1 fault in 181 clocks | PC2 admitted in 1,650 clocks | PC1 fault in 181 clocks |
| Row 2, same fault, externally committed prefix | 6 beats / 96 B | 0 B | 6 beats / 96 B |

All 36 combinations of three shapes, three policies and four response schedules passed their expected outcomes. The original/strict successful DDR result is 160 verified words. The shadow-only path reports 2,560 bytes to the scheduler and leaves all external words at their sentinel. External errors on stores 1/7/160 cut the original committed prefix to 0/6/159 words. The SRAM-only path bypasses those errors, accepts all 160 stores and issues PC2 each time. The two direct 3,250/3,290 successful timings independently equal the full-system op2 retirement deltas for the short and held-out storage rows. [Case results](scheduler.json) · [Storage position 28 complete descriptor subset](storage28-retire.csv.gz)

## Fences and success-path cost

A fully transparent write-through policy lets HP0 capture accepted AW/W bytes, honors byte strobes and updates the visible shadow only on the matching successful DDR B. It forwards the returned B upstream in order, invalidates affected cached lines on failed writes, flushes ownership tags on descriptor/rebind/reset according to the frozen contract, and retains the external token write. Both local and head clients use HP0 for scratch. The head uses existing multibeat writes and four lanes for weights. A production implementation would track each outstanding write burst and avoid stalling unrelated weights. The strict local replay already preserves the external response and demonstrates the full 1,600-clock difference disappears. Adding a 16-block SRAM mirror has no demonstrated timing benefit for this boundary.

The 21-position trace also permits an exact clean-path costing of sparse dirty-range writeback. Each retired private writer has a dense ROM destination, checked accepted bytes and original write responses. After each descriptor the following table counts the minimum number of contiguous bursts using a maximum of 16 beats without crossing a 4 KiB page. Its sparse counts assume success, fixed simulation bases, and no arbitration or reset. They are cost estimates for alternatives, not accepted substitutions. [Executable count and totals](fences.json)

| Flush boundary on the short request | Bytes written | B responses |
|---|---:|---:|
| Original actual private writes, 9,146 local + 1,890 head descriptors | 18,122,048 | 883,148 |
| Dirty output at every writer retirement, optimistically grouped | 18,122,048 | 71,314 |
| Dirty address union at each position | 861,504 | 3,381 |
| Dirty address union once for the request | 41,024 | 161 |

The strict local component is 866,516 B responses; the head component is 16,632. Dense grouping would reduce the local count to 54,682, with the head already at 16,632. At a raw 128 bits per 125 MHz clock, streaming the descriptor-level 18,122,048 bytes alone consumes at least 1,132,628 payload clocks (9.06 ms), before response waits. A TOKEN-only sparse flush would copy 41,024 dirty bytes per position, below the full 64 KiB. It cannot recover overwritten intermediate values at prior retirements. An epoch-only flush also loses per-position visibility. The cost table counts each observable result at most once per selected boundary; it makes no assumption that these costs overlap compute.

Held-out **storage position 28** has 29 visible keys, outside the selected 21-position request. Its complete 545 retiring PCs contain 41,311 local private single-beat writes and 792 head private write bursts. An op11 at PC23 performed 2,112 reads and 256 acknowledged writes in 24,160 clocks. The clean-path sparse union still covers 41,024 bytes. The snapshot captures a completed position during the separately running storage campaign; its result is limited to that position. [Held-out snapshot identity](storage28-identity.json)

## Formal feasibility boundary

The finite Yosys SAT miter covers every single failing location in a 16-word run, every proposed count inferred from one aggregate B, and success. Both worlds accept the same AW and all 16 W. A legitimate subordinate rejects a transaction containing a bad word, returns SLVERR and makes no update for that failed transaction. In the singleton baseline the confirmed prefix stops at the first error. Fail on word 7 in one world and word 12 in the other. The aggregate response is the same in both, but the required acknowledged-word masks are 0x003f and 0x07ff. A function receiving only the aggregate B cannot report both counts correctly, and the bulk memory update in this model loses both nonempty prefixes. The proof of universal observational equality for grouped writes fails. Ordered single-beat write-through prefix equality passes for all symbolic cases. This is a finite proof for the modeled fault semantics and excludes extra sideband information, retries and readback transactions. A physical controller may choose a different partial-update policy. [Formal miter](fence_miter.v) · [Proof and counterexample](formal-result.txt) · [Arm AXI burst response definition](https://developer.arm.com/-/media/Arm%20Developer%20Community/PDF/IHI0022H_amba_axi_protocol_spec.pdf#page=59)

An alternative with separate acceptance criteria could keep scratch in PL, give the existing oracle a coherent logical readback view at each retirement, and explicitly test faults at the new storage boundary. Under the current first-error contract, independent compute may still run ahead of an outstanding DDR store if the design suppresses later externally visible writes, preserves read and error ordering, and retires only after the real acknowledgment. Neither optimization has a measured scalar whole-request gain here. Physical integration is rejected for this candidate.

## Reproduction

Run from this directory. The formal check and fence ledger require Yosys and the public R42 trace checkout. The 36-case numeric replay additionally requires Icarus 12.0, Python 3.11+, and the licensed local scalar campaign named by the runner. Private weight and activation bytes stay in its new output directory.

```sh
./formal.sh /tmp/r43-new-formal
python3 fences.py "$SHORT16_ARCHIVE" > /tmp/r43-fences.json
cmp fences.json /tmp/r43-fences.json
nice -n 10 python3 run.py "$CAMPAIGN" "$NEW_PRIVATE_OUTPUT" > /tmp/r43-scheduler.json
cmp scheduler.json /tmp/r43-scheduler.json
```
