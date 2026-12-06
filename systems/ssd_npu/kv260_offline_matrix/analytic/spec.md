# Offline analytical design-space matrix for the KV260 Gemma accelerator

Scope: Gemma 3 270M Q8_0, warm, batch one, greedy decode. Arithmetic only.
No board, no Vivado, no timing of any stage. Every output value carries a
basis of `measured`, `derived` or `projected`.

## Requirements

| ID | Requirement |
| --- | --- |
| AM-1 | Units. 1 GB = 10^9 bytes, 1 MB = 10^6 bytes. A MAC is one scalar multiply-accumulate. Rates are GB/s and GMAC/s (10^9 MAC/s). Times are milliseconds per decoded token. |
| AM-2 | Model shape, from the pinned GGUF: width 640, FFN 2,048, 18 layers, 4 query heads, 1 KV head, head dimension 256, vocabulary 262,144, output head tied to the embedding. 15 layers attend to at most 512 cached positions and 3 layers attend to all. |
| AM-3 | Q8_0 weights are blocks of 34 bytes for 32 values. A matrix of r rows and k columns is `r * (k / 32) * 34` bytes and `r * k` MAC at batch one. |
| AM-4 | Kernels: output head, FFN gate plus up, FFN down, attention Q plus K plus V projections, attention output projection, and attention over the KV cache. |
| AM-5 | Attention over the cache at context n (cached positions). A layer attends to `min(n, 512)` positions if local and `n` if global. Keys and values are FP16, 256 values per position. With the shared KV head, one key row serves all 4 query heads: bytes are counted once and MAC four times. The unshared convention streams each row once per query head. MAC per layer is `2 * 4 * 256 * positions` (scores and weighted values). |
| AM-6 | KV tiles of T = 32, 64 or 128 cached positions within one decode step. Streamed positions round up to a multiple of T. Report tile count, padded bytes and tile buffer bytes. |
| AM-7 | Cold KV: every attended row is read from DDR each step. Persistent KV: rows stay in PL memory and only the new position is written each step. Report whether the resident rows fit the device's block and UltraRAM. |
| AM-8 | Transport configurations. `2p213`: two 128-bit ports at 213.33 MHz, calibrated to the measured head. `4p200`: four ports at 200 MHz, projected with the same efficiency. Efficiency is measured bytes per second divided by `ports * 16 bytes * clock`. |
| AM-9 | Lower bound per kernel: `max(bytes / B, MAC / R)`. R is the device ceiling of one MAC per DSP per cycle. Also report the multipliers needed for arithmetic to keep up with the stream. |
| AM-10 | Break-even. For each kernel and configuration, report the CPU time that the replaced stage must exceed for the offload to win, at overlap 0 and 0.5. No CPU stage time is assumed. Overlap is the unknown fraction of PL time hidden behind independent CPU work. |
| AM-11 | Output head only: project the inter-token latency from the measured residual, and report the ceiling with a zero-time head. |
| AM-12 | Exactness class per kernel: certificate available, or bit-exact floating point required. |

## Calibration inputs

Supplied by the campaign coordinator on December 6, 2026 for the two-port
213.33 MHz image. They were not re-read from raw board records here.

| Quantity | Value |
| --- | ---: |
| End-to-end rate | 11.383 tokens/s |
| Decode rate | 16.21 tokens/s |
| Inter-token latency | 61.70 ms |
| Head ioctl time | 26.45 ms |
| Residual | 35.25 ms |
| Reported read rate | 6.75 GB/s |
| Clock and slack | 213.33 MHz, +0.032 ns |
| LUT use | 11.9% |

## Assumptions and open questions

- `4p200` assumes DDR and the four HP ports sustain the same efficiency as
  two ports. This is unmeasured.
- Context lengths above 256 exceed the runtime's current `n_ctx`. Those rows
  describe the model, not the measured configuration.
- Per-command overhead (ioctl, DMA setup, cache synchronization) is inside
  the calibrated efficiency for the head and unknown for other kernels. FFN
  and projections need 18 to 72 commands per token.
- Overlap between PL work and CPU work is unknown.
- KV cache storage is taken as FP16 as stated for this study.
- Device memory: 144 RAMB36 at 36,864 bits and 64 URAM at 294,912 bits,
  parity bits included.
