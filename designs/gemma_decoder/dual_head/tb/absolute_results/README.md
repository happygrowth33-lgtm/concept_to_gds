# Absolute-time head replay

One aggregate budget serves all four HP ports. The full-vocabulary request reads 178,258,608 bytes in 696,323 bursts and writes token 67,689 with four byte enables. All six final full scans matched the ordered per-port address/result witness.

| Full op14 shared bandwidth | 125 MHz | 166.667 MHz | 200 MHz | 125 to 200 elapsed reduction |
|---|---:|---:|---:|---:|
| 6 GB/s | 29.710656 ms | 29.710568 ms | 29.710512 ms | 0.0005% |
| 12 GB/s | 25.166784 ms | 18.875256 ms | 15.729488 ms | 37.4990% |

| Bounded command | Shared bandwidth | 125 MHz | 166.667 MHz | 200 MHz | 125 to 200 elapsed reduction |
|---|---:|---:|---:|---:|---:|
| op14, 4,096 rows | 6 GB/s | 465.216 µs | 465.128 µs | 465.072 µs | 0.031% |
| op14, 4,096 rows | 9 GB/s | 394.176 µs | 310.392 µs | 310.336 µs | 21.270% |
| op14, 4,096 rows | 12 GB/s | 394.176 µs | 295.800 µs | 246.608 µs | 37.437% |
| op14, 4,096 rows | Unlimited | 394.176 µs | 295.800 µs | 246.592 µs | 37.441% |
| op16, 640 × 1,024 | 6 GB/s | 124.768 µs | 123.112 µs | 122.336 µs | 1.949% |
| op16, 640 × 1,024 | 9 GB/s | 106.976 µs | 84.432 µs | 83.648 µs | 21.807% |
| op16, 640 × 1,024 | 12 GB/s | 106.976 µs | 80.760 µs | 67.704 µs | 36.711% |
| op16, 640 × 1,024 | Unlimited | 106.976 µs | 80.760 µs | 67.696 µs | 36.719% |
| op17, gate/up/down | 6 GB/s | 711.984 µs | 708.544 µs | 706.832 µs | 0.724% |
| op17, gate/up/down | 9 GB/s | 589.224 µs | 476.432 µs | 474.744 µs | 19.429% |
| op17, gate/up/down | 12 GB/s | 589.224 µs | 442.400 µs | 372.320 µs | 36.812% |
| op17, gate/up/down | Unlimited | 589.224 µs | 442.400 µs | 369.008 µs | 37.374% |

The 4,096-row op14 is sufficient to expose the 9 GB/s crossover. At 6 GB/s the full scan spends essentially all the additional 200 MHz clock edges waiting for the shared data budget. The projected and fused-FFN cases preserve a compute and writeback component. Numerical and command timing depend on the model in the [experiment contract](../absolute-spec.md).

Each 125 and 166.667 MHz run observed minimum first-R/B distances of 192/96 ns. At 200 MHz they rounded up to 195/100 ns. The archived [per-port measurements](ports.csv) distinguish bandwidth deferral, latency waits, and VALID/READY backpressure. Their counts can overlap across ports.

The [machine-readable results](results.json) include command elapsed nanoseconds and picoseconds, both clock counts and physical traffic for every profile. Six short real-scheduler runs used the sequence cache-begin, op16, op17, op14. All ended with four retirements, zero stale completions and the 4,096-row token 3,549.

These results rank the fixture under assumed DDR service. Measuring board token rate and the mixed full decoder workload requires separate evidence.
