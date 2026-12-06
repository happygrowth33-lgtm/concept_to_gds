# Offline analytical design-space matrix for the KV260 Gemma accelerator

Revision 2, after independent review. Scope: Gemma 3 270M Q8_0, warm, batch
one, greedy decode. Arithmetic only. No board, no Vivado, no stage timing.

## Requirements

| ID | Requirement |
| --- | --- |
| AM-1 | Units. 1 GB = 10^9 bytes, 1 MB = 10^6 bytes. A MAC is one scalar multiply-accumulate. Times are milliseconds per decoded token. |
| AM-2 | Model shape: width 640, FFN 2,048, 18 layers, 4 query heads, 1 KV head, head dimension 256, vocabulary 262,144, tied output head. 15 layers attend to at most 512 positions and 3 attend to all. |
| AM-3 | A Q8_0 matrix of r rows and k columns is `r * (k / 32) * 34` bytes and `r * k` MAC. |
| AM-4 | Kernels: output head, FFN gate plus up, FFN down, attention Q plus K plus V, attention output projection, attention over the KV cache. |
| AM-5 | Head stream bytes are the physical command bytes, activation prefixes included: two ports `2 * (688 + 680 * 131072)`, four ports `4 * (688 + 680 * 65536)`. |
| AM-6 | Every time is a lower bound on PL time: `max(bytes / B, MAC / R)`. A CPU stage must take longer than the bound for an offload to win. This is necessary and not sufficient. No overlap credit is applied. |
| AM-7 | B takes four sensitivity values: 6.75 GB/s (rounded measured two-port rate), 10 GB/s, 12.637 GB/s (hypothetical: four ports at the two-port ioctl efficiency) and 12.8 GB/s (exact wire ceiling of four ports at 200 MHz). Only the first is tied to a measurement. |
| AM-8 | R is `mac_per_cycle * clock`. `mac_per_cycle` is a setting with values 16, 32, 64, 128 and 1,248. The last is one MAC per DSP per cycle and is an ideal. Each row carries a `gate` stating whether routed timing and resources are proven for that arithmetic at that rate. |
| AM-9 | Commands per token are reported two ways: one per matrix, and fused to one per layer for matrices that share an input (gate with up; Q with K and V). Command overhead is reported separately as a hypothetical, using the measured non-fabric time of one head command. |
| AM-10 | Attention at context n: a layer attends to `min(n, 512)` positions if local and n if global. FP16 keys and values, 1,024 bytes per position per layer with the shared KV head, read once for all four query heads. The unshared convention reads four times. MAC per position per layer is 2,048 (scores and weighted values). Softmax, masks and rescaling are outside the MAC count. |
| AM-11 | KV tiles of 32, 64 or 128 cached positions within one decode step. Report logical bytes, bytes padded to whole tiles, tile count and buffer size. |
| AM-12 | Cold KV reads every attended row each step. Persistent KV keeps rows in the PL and writes the new position. Report only whether the raw resident bytes fit block and UltraRAM. That is a capacity fact, not a feasibility claim. |
| AM-13 | Output head only: with the supplied residual unchanged, report the inter-token floor and the decode-rate upper bound. |
| AM-14 | Every row has a basis of `derived` or `projected`. Measured values appear only as calibration inputs and in checks. |
| AM-15 | The model must agree with the independent review's `results.json` on head bytes, the measured two-port counters, the four-port read floors and every attention point the review lists. |

## Calibration inputs

Supplied by the campaign coordinator for the two-port 213.33 MHz image:
11.383 tokens/s end to end, 16.21 tokens/s decode, 61.70 ms inter-token,
26.45 ms head ioctl, 35.25 ms residual, 6.75 GB/s, +0.032 ns slack, 11.9% LUT.

Read from the independent review (`../review/results.json`, 96 pooled head
calls at 213.33 MHz): 178,259,296 bytes per call, 6.7511 GB/s fabric rate,
26.404 ms fabric time, 26.444 ms ioctl, 0.0393 ms non-fabric ioctl time.

## Assumptions and open questions

- Four-port DDR efficiency is unmeasured.
- No CPU stage time is used. The matrix cannot say which kernel or which
  context length is worth building.
- The supplied 35.25 ms residual contains the CPU attention and FFN stages.
  A PL time for one of them must replace part of the residual, not add to it.
- Command overhead for kernels other than the head is unmeasured.
- Overlap between PL and CPU work is unknown and is given no credit.
- Contexts above 256 exceed the measured runtime's setting.
- Device memory: 144 RAMB36 and 64 URAM, 3,022,848 bytes with parity bits.
