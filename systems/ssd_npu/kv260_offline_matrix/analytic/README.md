# KV260 Gemma offline analytical design-space matrix

Arithmetic only, December 6, 2026. No board, no Vivado, no stage timing.
Requirements are in [spec.md](spec.md). `python3 model.py OUT_DIR` rebuilds
[matrix.json](matrix.json), [kernels.csv](kernels.csv) and
[attention.csv](attention.csv) and runs the checks ([check.log](check.log)).
It needs only the Python standard library.

Units: 1 GB = 10^9 bytes, 1 MB = 10^6 bytes, a MAC is one scalar
multiply-accumulate, times are ms per decoded token. Each row has a `basis`
of `measured`, `derived` (exact arithmetic on the measured rate) or
`projected` (depends on an unmeasured rate).

## Transport

| Configuration | Interface ceiling | Rate used | Basis |
| --- | ---: | ---: | --- |
| 2 ports, 213.33 MHz | 6.827 GB/s | 6.740 GB/s | Measured: 178,259,296 bytes in the 26.45 ms head ioctl, 98.7% of the ceiling |
| 4 ports, 200 MHz | 12.800 GB/s | 12.637 GB/s | Projected at the same 98.7% |

The reported 6.75 GB/s and the rate derived from the ioctl time agree within
0.2%. The ioctl time includes command overhead, so the 98.7% is a floor on
the stream efficiency.

## Weight kernels

Every Q8_0 kernel has 32 MAC per 34 bytes, so all are bound by bytes. The
arithmetic needs 31 multipliers to keep up with two ports and 61 with four,
of 1,248 DSPs. Break-even is the CPU time the replaced stage must exceed
with no overlap. Halve it for an overlap of 0.5.

| Kernel | MB per token | Commands per token | Break-even, 2 ports | Break-even, 4 ports | Exactness |
| --- | ---: | ---: | ---: | ---: | --- |
| Output head | 178.26 | 1 | 26.45 ms (measured) | 14.11 ms | Certificate |
| FFN gate and up | 50.14 | 36 | 7.44 ms | 3.97 ms | Bit-exact float32 |
| FFN down | 25.07 | 18 | 3.72 ms | 1.98 ms | Bit-exact float32 |
| Attention Q, K, V | 18.80 | 54 | 2.79 ms | 1.49 ms | Bit-exact float32 |
| Attention output | 12.53 | 18 | 1.86 ms | 0.99 ms | Bit-exact float32 |

- The four non-head kernels together are 106.54 MB: 15.81 ms on two ports,
  8.43 ms on four. They win only if their CPU stages take longer than that
  inside the measured 35.25 ms residual, before per-command overhead.
- Break-even times exclude per-command overhead, which is unmeasured for 18
  to 54 commands per token.

## Output head

| Configuration | Head | Inter-token | Decode rate | Basis |
| --- | ---: | ---: | ---: | --- |
| 2 ports, 213.33 MHz | 26.45 ms | 61.70 ms | 16.21 tokens/s | Measured |
| 4 ports, 200 MHz | 14.11 ms | 49.36 ms | 20.26 tokens/s | Projected |
| Head in zero time | 0 ms | 35.25 ms | 28.37 tokens/s | Ceiling |

The projection keeps the 35.25 ms residual fixed and assumes every token is
certified.

## Attention over the KV cache

FP16 keys and values, 1,024 bytes and 2,048 MAC per attended position per
layer with the shared KV head. Cold KV streams every attended row each step.

| Context | Attended positions (18 layers) | Cold MB per step | Cold bound, 2 ports | Cold bound, 4 ports | MAC bound |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 32 | 576 | 0.59 | 0.09 ms | 0.05 ms | 0.004 ms |
| 512 | 9,216 | 9.44 | 1.40 ms | 0.75 ms | 0.07 ms |
| 2,048 | 13,824 | 14.16 | 2.10 ms | 1.12 ms | 0.11 ms |
| 8,192 | 32,256 | 33.03 | 4.90 ms | 2.61 ms | 0.25 ms |

- **Tile size** changes cost only below one tile. At context 32, padding to
  T = 64 doubles the bytes (0.18 ms) and T = 128 quadruples them (0.35 ms on
  two ports). At 512 and above all three sizes divide the lengths and the
  bytes are equal. T sets the tile count (1,008, 504 or 252 at 8,192) and
  the buffer (32, 64 or 128 KB).
- **Shared KV head.** Streaming each row once per query head multiplies cold
  bytes by four: 132.12 MB and 19.60 ms at 8,192 on two ports. The MAC count
  is unchanged. Count bytes once and MAC four times.
- **Persistent KV** removes the stream (18,432 bytes appended per step) and
  leaves the MAC bound. It fits the 3.02 MB of block and UltraRAM only up to
  context 164. Every listed length except 32 is infeasible as persistent.
- **Short and long.** Cold attention is at most 1.40 ms at 512 and 4.90 ms
  at 8,192 on two ports. It can never recover more than the CPU time of the
  attention operators, which is unmeasured at these lengths. Lengths above
  256 exceed the measured runtime's context setting.
- Cold attention needs 64 or 128 multipliers to keep up, and bit-exact FP16
  to float32 reductions and softmax, which are not designed.

## Reading the matrix

1. On measured numbers only, the head on two ports is the one closed result.
2. Four ports is the largest projected step: 12.34 ms saved if DDR sustains
   12.64 GB/s. Below 6.74 GB/s in total it gains nothing.
3. A non-head kernel is worth building only when a profile of the current
   build shows its CPU stage above the break-even in the table. No such
   profile is used here.
4. Attention offload matters only at long context, and only as cold
   streaming, since persistent storage stops at 164 positions.

## Unknowns that decide the ranking

- Aggregate read rate of four HP ports.
- CPU time per stage on the current build, at each context length.
- Per-command overhead for kernels with 18 to 54 commands per token.
- Overlap between PL streaming and CPU work. Two concurrent PL kernels share
  the same DDR rate, so stream times add unless the CPU side hides them.

## Checks

`model.py` asserts the byte and MAC identities (head 178,257,920 bytes and
167,772,160 MAC; all weights 284,794,880 bytes), 32/34 MAC per byte, that the
calibration inputs are consistent with each other, that the two-port head
reproduces the measured ioctl and decode rate, that every bound is finite
and at least each of its terms, that required multipliers fit the device,
monotonic bytes in context, the shared and unshared ratios, and the
persistent limit of 164. Exactly one row is marked measured.

The calibration values were supplied by the campaign coordinator and were
not re-read from raw board records.
