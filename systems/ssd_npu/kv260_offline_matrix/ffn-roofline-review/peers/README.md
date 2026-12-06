# FFN peer review and corrections

Claude and Antigravity each produced an initial analysis, a cross-review and a final answer to the same numerical case. Their original conclusions appear below with attribution. Their final answers agreed on a bandwidth crossover at **195.3125 MHz** for four 16-byte ports running at 80% efficiency with a 10 GB/s external bandwidth cap. The evidence below identifies where earlier answers diverged from the executable model.

| Question | Evidence-based interpretation |
|---|---|
| What does 60.16 MAC/cycle represent? | The no-stall RTL simulation for layer-0 gate+up took 43,574 cycles. Dividing 2,621,440 MACs by that count gives 60.16065 MAC/cycle. The weight-stream ceiling is separately 64 × 32/34 = 60.23529 MAC/cycle. A synthetic stalled run took 58,433 cycles (44.8623 MAC/cycle). The actual board stall distribution is unmeasured. [Raw RTL cases](../../projections/parallel-results.json). |
| How large is a packed Q8_0 block? | 34 bytes contain 32 signed weights and their scale. Seventeen 16-byte beats span eight blocks, or 256 weights. A 640-element input row spans 20 blocks and has four residual blocks after two such groups. The 136-byte tail takes nine beats if each row ends on a beat boundary. A 2,048-element row spans 64 blocks with no residual group. This corrects the 64-weights-per-block premise in the AGY cross-review. |
| Can weight reuse help prefill? | A tile of weights can serve multiple prompt positions when buffers retain partial outputs and the implementation supplies enough compute. Prefill reuse needs a tile working set. The initial Claude answer’s whole-model residency test rules out too much. Increasing positions per tile raises ideal weight arithmetic intensity. Throughput also depends on activation traffic, buffering and compute. |
| Does 200 MHz improve speed? | With perfectly delivered four-port input, 10 GB/s is reached at 156.25 MHz. At 80% efficiency it requires 195.3125 MHz. Both crossovers assume the stated DDR cap and sustained service. A padded-format clock-ratio comparison only translates to throughput while the external memory has capacity to supply its extra bytes. |
| Do these rates translate to tokens/s? | For one pass over 75,202,560 FFN weight bytes, transfer time at 6.4 GB/s is 11.7504 ms and at 10 GB/s it is 7.520256 ms. The reciprocals, about 85.10 and 132.97, count weight passes/s. The Gemma graph also runs attention, activation functions, reductions, the output head and host/runtime work. No new on-board inference ran for this review. |
| Have the proposed fixes closed timing? | Repacking, FIFOs, register duplication and retiming are design hypotheses. The archived projection operator missed both setup and hold at 200 MHz. A lower clock helped setup, while hold still failed at 125 MHz. [Registered OOC route](../../physical/khh2-ooc-proj4-registered-01/summary.json) · [downclock sweep](../../physical/khh2-ooc-proj4-downclock-01/summary.json). |

| Provider | Initial review | Cross-review | Final numerical review | Engineering tokens |
|---|---|---|---|---:|
| Claude Fable 5.2 | [Initial](claude.md) | [Cross](claude-cross.md) | [Final](claude-signoff.md) | 26,892 |
| Antigravity Gemini 4 Carbon | [Initial](agy.md) | [Cross](agy-cross.md) | [Final](agy-signoff.md) | 37,894 |

The six CLI calls reported **64,786 engineering tokens**, including 5,173 cache-read tokens. Claude reported **US$0.5104906** at list valuation. Actual charges and Antigravity cost are unknown. Each session contributes one aggregate receipt. The scope excludes coordinator time and model calls from the earlier FPGA campaign. [Sanitized usage and receipt digests](usage.json).
