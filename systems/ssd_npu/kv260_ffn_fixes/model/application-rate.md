# Gemma full-request break-even for layer-0 gate/up

The physical KHH1 baseline delivered **11.383 output token/s**. Its median round spent 2,811.220 ms from prompt to last byte across two requests (6 and 28 input positions, 16 output tokens each). Prefill accounted for 961.610 ms, including 52.751 ms of output-head ioctl calls. The remaining 1,849.610 ms occurred outside prefill. The board trace reports no separate time for the replaced CPU gate/up phase.

The table covers one layer's 4,096 gate/up rows on one 128-bit input stream. Each time uses a hypothetical 125 or 200 MHz kernel clock and the no-source-stall cycles. The rates count prompt positions completing this operator.

| Schedule, token lanes | Cycles (ideal / seeded) | Weight MB / group | ms/position (125 / 200 MHz) | Positions/s (125 / 200 MHz) |
|---|---:|---:|---:|---:|
| 8 scalar calls, 1 | 1,393,072 / 1,856,448 | 22.28224 | 1.3931 / 0.8707 | 718 / 1,149 |
| B1 stationary, 1 | 174,155 / 232,077 | 2.78528 | 1.3932 / 0.8708 | 718 / 1,148 |
| B8 stationary, 1 | 655,766 / 655,893 | 2.78528 | 0.6558 / 0.4099 | 1,525 / 2,440 |
| B8 stationary, 4 | 174,483 / 232,524 | 2.78528 | 0.1745 / 0.1091 | 5,731 / 9,170 |
| B8 stationary, 8 | 174,463 / 232,504 | 2.78528 | 0.1745 / 0.1090 | 5,732 / 9,171 |

For the actual prompt lengths, a layer-0-only schedule needs five commands (6 positions, then 8+8+8+4). Using the measured four-lane cycles for each shape gives **872,131 cycles**, or 6.977 / 4.361 ms per two-request round at 125 / 200 MHz. This counterfactual assumes serial commands, continuous input and ready output. The B4/B6/B8 replays used storage-prompt activations. Exact model output after replacing the CPU floating-point operator remains unverified.

The five commands consume 13,949,792 input bytes. At 200 MHz, a 128-bit port peaks at 3.2 GB/s. If aggregate payload bandwidth drops to 80% of wire rate, the input-only floor is 5.449 ms. Writing all 1,114,112 Q40 result bytes over the same aggregate bandwidth would raise the transfer floor to 5.884 ms. Use the larger of the cycle and transfer times when the two overlap. Integrated conversion, launches, contention and exposed writeback add time.

For round i, let D be the elapsed CPU time actually removed from its critical path, C the complete installed replacement time, and Tᵢ the recorded round duration, all in seconds. The E2E rate is the median of 32/(Tᵢ − Dᵢ + Cᵢ). Any net gain requires Dᵢ > Cᵢ for that round. A 3% rate increase corresponds to 2.913% less elapsed time. The required net savings were 81.742, 81.880, 82.266 ms in rounds 1–3. On the median round a 3% target is 11.724 output token/s. Even at the ideal 200 MHz kernel time, meeting that round target requires removing at least **86.241 ms** of current layer-0 gate/up time across both prompts (2.536 ms per input position on average), plus all exposed integration overhead. The unknown D prevents a numerical full-model speedup prediction.

Board trace SHA-256 `13af5e76f28b21d4e3150316af8aaf512695aa9ca7b479cd322a0909cf5f6564`. Prefill top SHA-256 `2128305d449c8fb36ceb709ac9241c96e42b61dcbcaaf238bc523713cc0d3e3d`. Times exclude disk/model loading and follow the frozen warm KHH1 request boundary. Seeded stalls are simulated, and the two clock assumptions carry no physical validation here.
