# Resident R2 synthesis, R49 break-even budget and two-pass head candidate

**The scalar R2 top synthesized to 87,998 LUTs (75.13%), 35,776 registers, 41.5 block RAM tiles, 76 DSPs and zero URAMs.** The utilization and hierarchy reports match the two source-container SHA-256 values. The decoder accounts for 78,587 of those LUTs, including 40,231 in the head. These are nested counts. Placement, routing, timing, physical DDR service and board throughput were pending at this cutoff. The nibble-filter head is a separate experiment. [Synthesis report digests, used/available counts and source revisions](provenance.json)

## How much additional wall time can the scalar path absorb?

The historical current-libc KHH2 median took 3.031512 s for 32 delivered tokens, with 1.791285 s for the 30 post-first tokens. The two scalar resident MMIO traces took 2.861442 s and 1.737671 s respectively at an assumed 125 MHz with a simulated 24/12 response. Positive allowances below mean the measured control's deadline exceeds the simulated device interval. They must cover all differences in actual PL service and host work across the two requests combined. [Board control](../../roofline/khh2-libc18-control/README.md) · [Simulated intervals](../matrix.json)

| Historical comparison | Signed allowance over scalar trace |
|---|---:|
| Match the median delivered rate | +170.071 ms |
| Beat even the fastest of the three control rounds | Less than +169.866 ms |
| Reach 3% above the historical median delivered rate | +81.774 ms |
| Match the median post-first rate | +53.614 ms |

The paired board promotion rule still requires three quiet, attested rounds, positive delivered gains in each, a median paired gain of at least 3%, and the held-out correctness check. These historical deadlines cannot establish a paired verdict. The 32 scalar head commands cost 805.337 ms in simulation. The 32 KHH2 head ioctls in the median physical round cost 467.944 ms. On a scalar-minus-control basis that is **+337.393 ms** for heads and **−507.464 ms** for everything else. The latter residual includes KHH2 CPU body and host work. As a check, their sum is **−170.071 ms**. [Signed arithmetic and observed ioctl pins](results.json)

Across the two traces HP0 returned 2,761,856 write responses, including 2,711,136 for local ops 2–13. The same local ops issued 416,047 HP0 reads. If every extra latency cycle at 125 MHz extended the wall interval, one extra cycle would cost 22.095 ms for all writes, 21.689 ms for the local-write subset, or 3.328 ms for local reads. The write subset overlaps the all-write count. A peak of one outstanding transaction constrains concurrency on that channel, but work elsewhere can overlap a response. Wall-time penalties remain conditional. [Public trace replay](verify.py)

## Which part of the nibble design was measured?

Claude's one-port first-pass lane uses 360 bytes per row to compute an upper bound on the original head’s exact binary32 score. The test compared 589,824 real rows against an independent software bound with zero mismatches. All 16 directed cases reproduced in a separate run of the captured simulator. Its line-rate first-pass cost was 28.00 clocks/row versus 48.00 for the plain lane. Injected 30% input gaps and output stalls gave 36.59 clocks/row. The two standalone Yosys maps used 8,151 and 8,240 LUTs respectively and 2,155 registers and 42 DSPs each. A combined mode-select four-port head requires additional control, buffering and a second pass. Its integrated resource delta and routed clock are open. [Source, testbench and measured lane results](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/1b11ba20df6256f9e914edabcc7f61b867b709e6/designs/gemma_head_u_lane/evidence/RESULTS.md)

The original U-10 inequality omitted the reachable signed-byte product (−128) × (−128). The independent arithmetic review corrected the maximum eight-product lane sum to **131,072** and bounded the final rounded partials at **44,992,020,103,561,216** for finite binary16 scales. Frozen RTL remained byte-identical. The proof checks the endpoint logic and assumes the pinned HardFloat implementation of binary32 round-to-nearest-even. It also documents inclusive thresholding, lowest-ID ties, immutable input and issued-response fault handling for a future integrated head. [Corrected proof and real RTL extremes](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/cea11ddf553aebe931968ab2af01b6250739774d/designs/gemma_head_u_lane/independent/README.md)

The transaction model reconstructs all 262,144 rows of the tied embedding table byte-for-byte from two planes totaling 178,257,920 bytes. It charges one additional MiB of DDR scratch for upper bounds, plus on-chip control and queues. The software layout test detected all 262,144 selected one-bit mutations and eight quarter misaddresses. The modeled command reads both planes for each exact survivor, writes and reads back the bound table and includes final completion. The three 64-position software workloads had zero fallbacks. This historical model covers the proposed layout and traffic. A later four-port endpoint measured complete head commands at two inputs. [Matched RTL evidence](../matched-rtl/README.md) [Layout check](transaction-model/layout.json) · [Transaction and timing model](transaction-model/schedule.py)

| Assumed head MHz / aggregate GB/s | Line-rate lane, device delivered / post-first tok/s | Delivered gain vs scalar trace | Stressed lane, device delivered / post-first tok/s | Delivered gain vs scalar trace |
|---|---:|---:|---:|---:|
| 125 / 6 | 11.800 / 18.775 | +5.52% | 11.496 / 18.016 | +2.80% |
| 125 / 12 | 12.195 / 19.796 | +9.05% | 11.560 / 18.175 | +3.37% |
| 200 / 6 | 11.908 / 19.052 | +6.48% | 11.908 / 19.052 | +6.48% |
| 200 / 12 | 13.255 / 22.749 | +18.52% | 12.778 / 21.380 | +14.26% |

Each row replaces the 32 scalar head intervals and adjusts the 64 tied embedding loads. Other MMIO time stays fixed at 125 MHz. The two denominators are 32 delivered and 30 post-first tokens. Bandwidth is a scenario input with equal per-port reservations and a one-beat-per-clock cap. A 200 MHz head requires a clock crossing and separate timing closure. Applying the stalled lane observation to every head is a sensitivity case. None of these modeled rates carries a board score. [All eight replayed combinations](results.json)

## Reproduction and source

Run `python3 -B verify.py | diff - results.json` from this directory after fetching the short and storage trace refs listed in the parent results README. It uses the public KHH2 request records, both AXI traces, sanitized per-port counts and the captured lane results. The projected rates match all eight original model scenarios within a relative tolerance of 10⁻¹². No model weights, hidden activations or survivor-ID lists are needed. [Public trace input instructions](../README.md)

Claude’s full HDL, differential testbench, independent oracle, input digests and timing receipts are reachable at the frozen lane commit through the published finite-domain review branch. Real-row capture requires the owner's private inputs. The public synthetic directed cases and the independent arithmetic proof use no model weights. [Reusable frozen lane and tests](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/1b11ba20df6256f9e914edabcc7f61b867b709e6/designs/gemma_head_u_lane) · [Full signed-byte arithmetic review](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/cea11ddf553aebe931968ab2af01b6250739774d/designs/gemma_head_u_lane/independent/README.md)

The transaction schedule and layout checker come from Codex commit `3d8e7e45d39a4fddea44f81601cb3c65d69cffa2`. To use the optional layout checker with the original model, place the source files under `experiments/kv260-full-runtime/head-filter-memory` in the compatible runtime checkout with sibling `pack.py` and `resident4/profile.json`. The R49 joint budget study is attributed to Antigravity. Its original artifact hashes and the physical cutoff are bound in the compact receipt. [Source provenance](provenance.json)
