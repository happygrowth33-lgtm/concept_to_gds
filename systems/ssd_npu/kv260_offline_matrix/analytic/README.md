# KV260 Gemma offline analytical design-space matrix

Revision 2, December 6, 2026, corrected after independent review. Arithmetic
only: no board, no Vivado, no stage timing. Requirements are in
[spec.md](spec.md).

    python3 model.py OUT_DIR [REVIEW_RESULTS_JSON]

rebuilds [matrix.json](matrix.json), [kernels.csv](kernels.csv) and
[attention.csv](attention.csv) and runs the checks ([check.log](check.log)).
It needs only the standard library and `../review/results.json`.

## How to read a number

Every time here is a **lower bound on PL time**, `max(bytes / B, MAC / R)`.
A CPU stage has to take longer than the bound for an offload to win. Passing
that test is necessary and not sufficient: command overhead, stalls, unproven
arithmetic and softmax only add time. No overlap credit is applied anywhere.

- 1 GB = 10^9 bytes. A MAC is one scalar multiply-accumulate.
- B is one of four sensitivity values. Only 6.75 GB/s is tied to a
  measurement (6.7511 GB/s fabric rate on two ports at 213.33 MHz). 10 GB/s
  is a sensitivity point. 12.637 GB/s is hypothetical: four ports at the
  two-port efficiency. 12.8 GB/s is the exact wire ceiling of four ports at
  200 MHz and cannot be reached with any stall.
- R is `mac_per_cycle × clock`, with `mac_per_cycle` a setting of 16, 32, 64,
  128 or 1,248. The value 1,248 (one MAC per DSP per cycle) is an ideal.
- Each row has a `gate`. Exactly one is closed: the two-port head at 32 MAC
  per cycle, routed at 213.33 MHz and measured. All others are open.

## Weight kernels: stream floor

| Kernel | MB per token | 6.75 GB/s | 10 GB/s | 12.637 GB/s | 12.8 GB/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Output head, four ports | 178.26 | 26.41 ms | 17.83 ms | 14.11 ms | 13.93 ms |
| FFN gate and up | 50.14 | 7.43 ms | 5.01 ms | 3.97 ms | 3.92 ms |
| FFN down | 25.07 | 3.71 ms | 2.51 ms | 1.98 ms | 1.96 ms |
| Attention Q, K, V | 18.80 | 2.79 ms | 1.88 ms | 1.49 ms | 1.47 ms |
| Attention output | 12.53 | 1.86 ms | 1.25 ms | 0.99 ms | 0.98 ms |

Head bytes are the physical command bytes with activation prefixes:
178,259,296 on two ports and 178,260,672 on four. The unique weights are
178,257,920.

## Weight kernels: arithmetic floor

A Q8_0 stream carries 32 MAC per 34 bytes. Keeping up with the stream needs
29.8 MAC per cycle at 6.75 GB/s and 213.33 MHz, 47.1 at 10 GB/s and 60.2 at
12.8 GB/s (both at 200 MHz). Below that, arithmetic is the limit. For the
four-port head at 200 MHz:

| MAC per cycle | Arithmetic floor | Limit at 12.8 GB/s |
| ---: | ---: | --- |
| 16 | 52.43 ms | MAC |
| 32 | 26.21 ms | MAC |
| 64 | 13.11 ms | Bytes |
| 128 | 6.55 ms | Bytes |
| 1,248 (ideal) | 0.67 ms | Bytes |

A separate capacity study in `../capacity` logic-mapped 16 to 128 int8 lanes
with achieved frequency unknown. Float32-exact scaling and accumulation for
the non-head kernels are not designed.

## Commands per token

| Kernel | One per matrix | Fused per layer | Hypothetical overhead, per matrix | Fused |
| --- | ---: | ---: | ---: | ---: |
| Output head | 1 | 1 | 0.04 ms | 0.04 ms |
| FFN gate and up | 36 | 18 | 1.42 ms | 0.71 ms |
| FFN down | 18 | 18 | 0.71 ms | 0.71 ms |
| Attention Q, K, V | 54 | 18 | 2.12 ms | 0.71 ms |
| Attention output | 18 | 18 | 0.71 ms | 0.71 ms |

Gate and up share one input vector, and so do Q, K and V, so each group can
be one command per layer. The overhead columns assume each command costs the
0.0393 ms measured outside the fabric for one head command. That is an
assumption. Result read-back and activation hand-off are not included.

## Output head

With the supplied 35.25 ms residual unchanged and every token certified:

| B | Head floor | Inter-token floor | Decode rate upper bound |
| ---: | ---: | ---: | ---: |
| 6.75 GB/s | 26.41 ms | 61.66 ms | 16.22 tokens/s |
| 10 GB/s | 17.83 ms | 53.08 ms | 18.84 tokens/s |
| 12.637 GB/s | 14.11 ms | 49.36 ms | 20.26 tokens/s |
| 12.8 GB/s | 13.93 ms | 49.18 ms | 20.33 tokens/s |
| Head in zero time | 0 ms | 35.25 ms | 28.37 tokens/s |

The first row agrees with the measured 61.70 ms and 16.21 tokens/s. The
others are upper bounds on rate, not predictions.

## Attention over the KV cache

Shared KV head, cold read, FP16. Logical bytes; stream floor only.

| Context | Layer positions | MB per step | 6.75 GB/s | 10 GB/s | 12.8 GB/s | MAC per step |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 32 | 576 | 0.59 | 0.087 ms | 0.059 ms | 0.046 ms | 1,179,648 |
| 512 | 9,216 | 9.44 | 1.398 ms | 0.944 ms | 0.737 ms | 18,874,368 |
| 2,048 | 13,824 | 14.16 | 2.097 ms | 1.416 ms | 1.106 ms | 28,311,552 |
| 8,192 | 32,256 | 33.03 | 4.893 ms | 3.303 ms | 2.580 ms | 66,060,288 |

- **Arithmetic.** FP16 attention has 2 MAC per byte, so keeping up needs 63
  MAC per cycle at 6.75 GB/s, 100 at 10 GB/s and 128 at 12.8 GB/s. At 64 MAC
  per cycle and 200 MHz the arithmetic floor (5.16 ms at 8,192) exceeds the
  stream floor. No FP16 MAC, mask or softmax datapath exists, so every
  attention gate is open and the MAC count understates the work.
- **Tile size.** Tiles of 32, 64 or 128 positions give 1,008, 504 or 252
  tiles at 8,192. Padding to whole tiles adds bytes only at context 32: two
  times at T = 64 and four times at T = 128.
- **Shared KV head.** Reading rows once per query head multiplies bytes by
  four (132.12 MB at 8,192). MAC is unchanged.
- **Persistent KV.** The raw resident bytes fit the 3.02 MB of block and
  UltraRAM up to context 164. This is a byte count only. It says nothing
  about ports, layout or timing. Of the listed lengths only 32 fits.
- **Which context matters cannot be inferred here.** That needs the CPU
  attention time at each length on the same KV layout and masks. The 35.25 ms
  residual already contains CPU attention, so a PL attention time replaces
  part of it and must not be added to it.

## Checks

`model.py` asserts byte and MAC identities, consistency of the supplied
calibration, that each bound equals the larger of its two terms, that no row
carries an overlap credit, that bounds fall monotonically with B and with MAC
per cycle, fused and per-matrix command counts, the shared to unshared ratio,
the raw-byte limit of 164 and that exactly one gate is closed.

Against the independent review (`results.json`, SHA-256 dab91e9a…, read at
run time): two-port and four-port head bytes, measured ioctl and fabric rate
within rounding of the supplied values, the stream floor at the measured rate
equal to the measured fabric time and not above the ioctl time, the four-port
read floors at 6.75, 10 and 12.8 GB/s, and all 36 attention points
(positions, tiles, MAC, logical and padded bytes, read floors).

Result: 105 kernel rows and 960 attention rows, all checks passed.

## Changes from revision 1

- Times are stated as lower bounds on PL time and as necessary conditions.
  The half-overlap break-even column is removed.
- B is a sensitivity axis of 6.75, 10, 12.637 and 12.8 GB/s in place of two
  fixed configurations.
- The arithmetic rate is a `mac_per_cycle` setting with a resource and timing
  gate, in place of a fixed 1,248 DSPs.
- "Feasible" for persistent KV is replaced by a raw-byte fit.
- Commands are listed per matrix and fused per layer.
- Head bytes include activation prefixes for two and four ports.
- Statements about which context makes attention worthwhile, and the share
  of the residual, are removed.
- Results are validated against the independent review.
