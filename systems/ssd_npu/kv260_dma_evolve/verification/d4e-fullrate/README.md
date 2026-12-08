# D4e head retiming under fixed DDR service

Claude's four-way RTL comparison found that Tier 1 preserved numerical output and ordered per-port traffic. At simulated 200 MHz and a shared 12 GB/s, it added 16 ns on each of the two projection fixtures and 1.152 µs on the layer-10 fused FFN. Adding the pipelined Q8 arithmetic increased the 4,096-row head interval from 246.624 to 272.224 µs under the same conditions. [Producer report](producer/README.md) · [Original summary](producer/summary.json)

| Simulated fixture, 200 MHz head and 12 GB/s aggregate | Original | Q8 pipeline only | Tier 1 | Full Tier 2 |
|---|---:|---:|---:|---:|
| op14, first 4,096 vocabulary rows | 246.608 µs | 272.208 µs | 246.624 µs | 272.224 µs |
| op16, layer-0 Q projection, 640 × 1,024 | 67.704 µs | 74.104 µs | 67.720 µs | 74.120 µs |
| op17, layer-10 decode fused FFN | 372.320 µs | 398.680 µs | 373.472 µs | 399.832 µs |

The retained directory contains **42 three-command slice runs**. Six clock/rate combinations were run on all four variants (24 runs, 72 timed commands). Another 18 runs sampled the original, Q8 pipeline only and full Tier 2 at additional head clock periods. The producer README's count of 30 omits some records. There are also two full-vocabulary Q8-only records and two saved R39 baseline records. The 250 MHz records still show small differences at 12 GB/s, including 356.896 µs original versus 357.872 µs full Tier 2 on op17. [All saved records and terminal logs](producer/results) · [Independent audit](audit.json)

**Clock and responder contract.** The system clock period was 8,000 ps (125 MHz). Head period/phase pairs in ps were 6,000/1,177, 5,500/911, 5,000/731, 4,500/653 and 4,000/577, giving 166.667, 181.818, 200, 222.222 and 250 MHz. Only 166.667 and 200 MHz have the four-way matrix, at each of 6, 9 and 12 decimal GB/s. The rotating arbiter shares one aggregate byte budget across all four read and four write channels, with a 16-byte beat. First R must follow accepted AR by at least 192 ns. B must follow the later of accepted AW and final W by at least 96 ns. Reported elapsed time spans system-domain command acceptance through first visible retirement. The held retirement and final handshake follow this interval. Logical depth estimates count mapped logic levels. Routed slack, achieved head frequency and board throughput remain unmeasured. [Responder and cycle boundary](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/8f8311a26e80aabe0f838dc0fb0f4889e81bea3e/designs/gemma_decoder/dual_head/tb)

**Source and equality.** Tier 1 changes descriptor legality, the FFN floating-point bridge and the registered input unpacker. It keeps original Q8 arithmetic. Q8-only changes that arithmetic alone, and full Tier 2 applies all four changes. Each of the 86 source hashes per build was checked against its named R39 revision, extended clock enumeration, and renamed drop-in bytes. The original, Q8-only and full builds pin `4bedfcbc`. True Tier 1 pins `8f8311a2`, which changed the results collector, publication and spec. The recorder and simulation core match. [Four original drop-in sources](head200-ready) · [Per-build source hashes](producer/results)

Every slice receipt binds the same 496,968-byte witness (SHA-256 `6a17f53c8c4b944a9a366642f6a7d049f13a56b52b7a0fb7ba1d66bf289535f6`). Independent offline review parsed the archived R39 witness into each ordered per-port address/burst-length sequence and result, checked alignment, 4 KiB boundaries, accepted handshakes and beat totals, and compared the results against 4,096 native projection bytes, 2,560 native FFN bytes and an independently computed head argmax. The op14 fixture uses the actual weight rows and a synthetic one-hot input, selecting token 3,549 for the slice and 67,689 for the full vocabulary. Source fixture digests, projection and head arena digests, and every recorded variant witness hash were checked. The variants share the baseline witness by digest. [Independent witness and output digests](witness-check.json) · [Fixture pins](baseline/fixture-sha256.json)

**Clock break-even at 12 GB/s.** Linear interpolation in head *period* between measured profiles gives the following crossover frequencies. They depend on the latency model, sampling phase and workload. The maximum in each column is the estimate for matching all three sampled operations. Full Tier 2 needs about 221.09 MHz for that condition against the 200 MHz original; the 4,096-row head by itself crosses at 220.83 MHz. No interpolated frequency constitutes a timing-closure result.

| Fixture | Q8-only vs original 166.667 MHz | Full vs original 166.667 MHz | Q8-only vs original 200 MHz | Full vs original 200 MHz |
|---|---:|---:|---:|---:|
| op14 | 184.01 MHz | 184.02 MHz | 220.82 MHz | 220.83 MHz |
| op16 | 183.02 MHz | 183.06 MHz | 219.51 MHz | 219.54 MHz |
| op17 | 180.11 MHz | 180.64 MHz | 220.21 MHz | 221.09 MHz |

**Request-level interpretation.** Tier 1's representative 200 MHz decode position costs an estimated 0.02133–0.02190 ms extra. The extrapolation applies the measured single Q-projection delta to 72 projection commands per position, the layer-10 FFN delta to 18 FFNs per position, and the slice-head delta to 16 heads per request. For 21 short or 43 storage positions the resulting scenarios are **0.448–0.460 ms short** and **0.917–0.941 ms storage**, across 6–12 GB/s. The claim “under 0.03 ms” fits the representative *position*. The matrix has no complete request measurement establishing that request cost, or an exact **+42.54 ms** Tier 2 request penalty.

At 200 MHz the measured 262,144-row head-only original/Q8-only intervals are 15.729488/17.367888 ms at 12 GB/s and 29.710512/29.710536 ms at 6 GB/s. The deltas are **1.638400 ms** and **24 ns** on the tested one-hot vector. Repeating the former 16 times gives 26.2144 ms for 16 identical scans under that model. Whole-request timing also depends on actual body commands, activations, dispatch and host work. Full-vocabulary Tier 1, full-vocabulary Tier 2, and production-wrapper scheduler timing are outside this four-way matrix. [Full-row original](baseline) · [Q8-only runs](producer/results/q8p2)

**Replay.** From this directory, with Python 3.10+ and the published R39 Git object:

```sh
git fetch origin refs/heads/experiment/img03-head-axi-absolute-r39
python3 -B verify.py | diff - audit.json
shasum -a 256 -c SHA256SUMS
```

To repeat the witness and fixture recheck with the original private campaign, run `python3 -B private_check.py /path/to/campaign | diff - witness-check.json`. The saved producer scripts use their original relative paths. For private simulation reproduction, restore the producer directory as `build/kv260-max-campaign/full-npu/d4e-fullrate`, its sibling `head200-ready`, the pinned R39 worktree and the private fixture layout documented by the [R39 absolute-time contract](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/8f8311a26e80aabe0f838dc0fb0f4889e81bea3e/designs/gemma_decoder/dual_head/tb/absolute-spec.md). The independent archive checks read existing records and perform no simulation or board access.
