# Full-model roofline, Gemma 3 270M Q8_0 on KV260

Calculated December 8, 2026 by `model.py`. Every row is a lower bound on time
(upper bound on tokens/s). The only measured throughput is the ringed point:
16.21 decode tokens/s with the head in the PL on two ports at 213.33 MHz. The
model reproduces that point at 61.65 ms against 61.70 ms measured.

![roofline](roofline.png)

## Contracts

| Contract | Meaning | Status |
| --- | --- | --- |
| A | Head in PL with certificate, 18 layers on CPU. Exact scores. | current campaign rule, measured |
| B | Every operator in PL, Q24.40 products. Token identity instead of exact scores. | separate contract, needs owner decision |
| C | Every operator in PL replaying CPU float32 order. Exact scores. | arithmetic verified bit for bit in `../exact/` (0 of 210,182,144 values differ); `expf` recipe, RTL, resources and timing open |
| D | Head and FFN in PL, attention on CPU. | CPU share assumed proportional to bytes, not measured |

## Bytes per token

| Item | Bytes | Share of weights |
| --- | ---: | ---: |
| Head, 262,144 × 640 | 178,257,920 | 62.6% |
| FFN, 18 layers (gate, up, down) | 75,202,560 | 26.4% |
| Attention projections, 18 layers (Q, K, V, output) | 31,334,400 | 11.0% |
| All weights | 284,794,880 | 100% |
| Key/value re-read, FP16, context 32 / 512 / 2,048 / 8,192 | 0.59 / 9.44 / 14.16 / 33.03 MB | assumption |

## Matrix (tokens/s upper bound)

| Contract | Context | 6.38 GB/s (2 ports 200, measured rate) | 6.75 GB/s (2 ports 213, measured rate) | 10 GB/s | 12.66 GB/s (4 ports at measured efficiency) | 12.8 GB/s (wire ceiling) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A exact, head only | calibration run | 15.8 | 16.2 | 18.8 | 20.3 | 20.3 |
| B or C, full token | 32 | 22.4 | 23.7 | 35.0 | 44.4 | 44.9 |
| B or C, full token | 512 | 21.7 | 22.9 | 34.0 | 43.0 | 43.5 |
| B or C, full token | 2,048 | 21.4 | 22.6 | 33.5 | 42.3 | 42.8 |
| B or C, full token | 8,192 | 20.1 | 21.2 | 31.5 | 39.8 | 40.3 |
| D head + FFN (assumed) | calibration run | 20.0 | 20.9 | 28.0 | 32.9 | 33.1 |

Exact values for all 50 rows: `matrix.csv`, `matrix.json`.

## Achieved and required read rate

Achieved: 6.38 GB/s at 200 MHz and 6.75 GB/s at 213.33 MHz on two ports,
98.9% of the two-port wire rate. No four-port measurement was found in the
evidence read for this model. Antigravity's audit in
`../../system-roofline-audit/README.md` states a four-port bound of 11.8 GB/s
from shared DDR4-2400 limits. I have not checked that figure.

| Target | Contract A needs | Full token needs (context 32 to 8,192) |
| --- | ---: | ---: |
| 16.21 tokens/s (today) | 6.74 GB/s | 4.63 to 5.15 GB/s |
| 20 tokens/s | 12.09 GB/s | 5.71 to 6.36 GB/s |
| 25 tokens/s | 37.5 GB/s | 7.14 to 7.95 GB/s |
| 32.42 tokens/s (2×) | not reachable | 9.25 to 10.30 GB/s |
| 40 tokens/s | not reachable | 11.42 to 12.71 GB/s |

Contract A cannot pass 28.4 tokens/s at any read rate, because 35.25 ms per
token stays on the CPU. Four ports under contract A give at most 20.3.

## Resource assumptions

- One projection engine per 128-bit port keeps up with the port (simulated:
  15.996 bytes per clock per engine).
- Four engines, FIX1 routed at 125 MHz: 14,915 LUT (12.7%), 11,540 FF, 8 DSP.
  200 MHz misses by 0.273 ns on that route.
- Device: 117,120 LUT, 234,240 FF, 1,248 DSP, 144 RAMB36, 64 URAM.
- Not estimated: norm, GELU, softmax, RoPE, requantizer, key/value cache
  controller, sequencer, four-port shell.

## Limits

- Bounds count DDR reads only. Operator latency, control, result write-back
  and key/value writes are not included.
- Contract A rows assume the CPU residual stays 35.25 ms. The board currently
  shows a host-side slowdown that the coordinator is investigating.
- Key/value format and re-read policy are assumptions.
- Contract D is not a measurement and must not be used as a projection.
