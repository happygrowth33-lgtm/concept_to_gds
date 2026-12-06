# Independent offline matrix review

Run `python3 build/kv260-max-campaign/offline-matrix/review/check.py` from
the workspace. It reads the preserved physical KHH1 counters and emits
the complete 12-point analytical attention matrix. The checked output is
`results.json`.

## Two measured head clocks

Each row pools 96 measured search head calls from the same two prompts.
Each call reads 178,259,296 bytes and scores 262,144 vocabulary rows.
The frequency derives from the board's 99,999,999 Hz enabled reference
and the corresponding routed MMCM ratio. Warmup and held-out prompts
are outside this calibration.

| Nominal fabric MHz | Effective bytes/cycle | Fraction of 2 × 16-byte clock width | Fabric GB/s | Mean ioctl ms |
|---:|---:|---:|---:|---:|
| 200 | 31.92287 | 99.759% | 6.38457 | 27.97167 |
| 213.333 | 31.64590 | 98.893% | 6.75112 | 26.44371 |

Holding out 213.333 MHz and freezing bytes/cycle and host overhead at
the 200 MHz values predicts 26.17529 ms fabric and 26.22665 ms ioctl.
The observed durations are 26.40439 ms and 26.44371 ms. The fabric
residual, predicted minus measured, is −0.22909 ms or −0.868%.
Reversing the clocks yields +0.24437 ms or +0.875%. The corresponding
holdout pooled application prediction, 11.41765 versus 11.37150
token/s, uses a fixed host residual. These are sequential experiments
on one architecture, one board, and two short prompts. They calibrate
this local clock range, with no direct evidence for four port DDR
efficiency or for attention performance.

## Attention arithmetic and traffic

The raw model metadata reports 18 layers, four query heads, one KV
head, width 256 for key and value, local window 512, and FP16 KV
buffers. Its actual physical model trial used context 256. For an
analytical decode at length L including the newest token, the visible
layer-position count is `15 * min(L,512) + 3 * L`. The logical load is
1,024 bytes per layer-position if all four query heads reuse a single
K/V read. QK and PV cost 1,024 MAC each per layer-position. Tile size
changes the number of visits and possible tail transfer padding.

| Visible context | Layer positions | Logical KV read MiB | QK + PV MAC | Tiles at 32 / 64 / 128 | Ideal load ms at 6.75 / 10 / 12.8 GB/s |
|---:|---:|---:|---:|---:|---:|
| 32 | 576 | 0.5625 | 1,179,648 | 18 / 18 / 18 | 0.087 / 0.059 / 0.046 |
| 512 | 9,216 | 9 | 18,874,368 | 288 / 144 / 72 | 1.398 / 0.944 / 0.737 |
| 2,048 | 13,824 | 13.5 | 28,311,552 | 432 / 216 / 108 | 2.097 / 1.416 / 1.106 |
| 8,192 | 32,256 | 31.5 | 66,060,288 | 1,008 / 504 / 252 | 4.893 / 3.303 / 2.580 |

Only the 32-context row is partial on this grid. If software issues
full padded reads, 64-position tiles require 1.125 MiB and 128-position
tiles require 2.25 MiB. The results include both logical loads and this
padding sensitivity. Query and result movement, new-KV writes, score
spills, mixed workloads, re-reads, and launch/protocol overhead remain
outside the logical payload. A new FP16 K/V write is 18 KiB per decoded
token across the layers before cache layout, independent of those reads.

Softmax belongs inside the correctness and latency boundary. A tiled
implementation needs a per-head running maximum, denominator, and
256-component weighted output. Each tile must rescale prior sums when
the maximum rises, respect local and causal masks, then normalize once.
The MAC count excludes exponentials, reductions, rescales, masks and
normalization. Full-head Q8 throughput gives no FP16 attention compute
rate. A useful performance budget includes actual fabric bandwidth,
QK/PV throughput, softmax, staging, and per-layer synchronization at each
tested length.

CPU break-even requires the same CPU attention subgraph duration at
each context length, using a matched KV representation, layer mask,
and token stream. The bandwidth-only time is the most optimistic
replacement cost shown. The roughly 35.25 ms post-first residual from
the short KHH1 trial includes CPU attention and host-side head work, so
adding an FPGA attention estimate to that residual would double-count
the part being replaced. No yield, energy, actual context speedup, or
softmax correctness can be inferred from this matrix.
