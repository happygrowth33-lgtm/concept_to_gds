# Short-prompt img03 head-clock sensitivity

The selected 24/12 scalar RTL trace attributes **55.75% of prompt-to-first wall clocks** and **71.06% of post-first decode wall clocks** to the shared resident head. Across the whole 16-output request, the fraction is **68.04%**. The request used six input prompt tokens, fifteen feedback calls, four attention lanes and the HP0 read-line buffer. All sixteen MMIO outputs agreed with their DDR results and reference token IDs. [Raw trace and original verification](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/c9e44e1f978a7596c35abc9ca2a3c600aed4aaa8/designs/gemma_decoder/tb/ffn4/evidence/short16-lines1-24-12)

| MMIO interval | op14 vocabulary head | op16 projections | op17 FFN | Head service / all command service | Outside command service | Wall clocks |
|---|---:|---:|---:|---:|---:|---:|
| Prompt to first, positions 0–5 | 3,145,849 | 3,525,876 | 7,954,632 | 14,626,357 / 26,226,665 (55.77%) | 10,317 | 26,236,982 |
| Post-first decode, positions 6–20 | 47,187,735 | 8,814,690 | 19,886,580 | 75,889,005 / 106,771,269 (71.08%) | 24,345 | 106,795,614 |
| Prompt to final, positions 0–20 | 50,333,584 | 12,340,566 | 27,841,212 | 90,515,362 / 132,997,934 (68.06%) | 34,662 | 133,032,596 |

The trace records one nonoverlapping interval per command from the issue edge to the retirement edge, using their difference in clock counts. The MMIO wall starts immediately before the token submission writes and ends after result/status and counter readback. It includes polling, inter-command cycles and other time outside measured service. The BEGIN retirement at position 0, PC 0 accounts for three of the 1,072 startup clocks before the first token submission. The 11,430 in-window retirements plus BEGIN match the trace's 11,431. Adding startup to the prompt-to-final interval gives the observed terminal counter of 133,033,668. The full-device deck executes 108 prompt FFN commands, including layer 17 at all six positions. That workload differs from the native op17 unit capture, which prunes five final-layer prompt positions. [Harness implementation](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/c9e44e1f978a7596c35abc9ca2a3c600aed4aaa8/designs/gemma_decoder/tb/ffn4/ffn_system.cpp) · [Per-position reconciliation and per-op traffic](result.json)

## Arithmetic sensitivity

The counterfactual time in seconds is `(wall − head service) / 125e6 + head service / head_hz`. Every recorded head-service cycle, including memory wait, contracts in proportion to the proposed clock. Other service and all measured gaps stay fixed. The 166.667 MHz column uses an exact 6 ns period. The model assumes zero incremental CDC cost and sufficient DDR service to preserve every head-cycle count. A fixed external latency in nanoseconds or bandwidth in bytes/s can reduce these gains.

| Assumed head clock | Prompt to first | Prompt to final, 16 outputs | 15 post-first outputs |
|---|---:|---:|---:|
| 125 MHz | 209.90 ms | 15.034 tokens/s | 17.557 tokens/s |
| 166.667 MHz | 180.64 ms | 18.115 tokens/s (1.205×) | 21.350 tokens/s (1.216×) |
| 200 MHz | 166.02 ms | 20.184 tokens/s (1.343×) | 23.935 tokens/s (1.363×) |

These are simulator-MMIO arithmetic sensitivities. Application startup, hardware frequency closure, physical AXI delays, runtime and detokenization require separate observations. R36's integrated dual-clock witnesses exercise a reduced eight-row op14 and native op16/op17 jobs with a responder that scales with the head clock, at several clock phases. The integration team's L10-decode native FFN trace spans 599.336 µs at 125 MHz, 449.560 µs at the 6 ns period and 1,177 ps phase offset, and 374.632 µs at the 5 ns period and 731 ps offset. Those bounded command timings include seven system clocks of retirement backpressure. Claude supplied the bridge and timing cuts. The R32 ablation verified actual FFN words and all AXI traffic across 121 native cases, and the combined D4 cuts increased isolated 24/12 op17 cycles from 73,655 to 75,061 with LEGAL2 held constant. Neither witness supplies a measured full-vocabulary dual-clock service time. [R36 integration and boundaries](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/f66fbab2b4fba518ff09f78f6bae5e39cce58485/designs/gemma_decoder/dual_head/results.json) · [R32 native ablations](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/ce8c4e79fd1a9dc747aa5308111f28e41dce5d07/designs/gemma_resident_head/tb/d4/result.json)

## Comparison and next candidate

The archived R15 calibrated roofline used a seven-position request on RTL `45165b397`, nominal memory timing and one measured decode position repeated fifteen times. Its one decode contained 5,045,530 head clocks across 6,512,350 service clocks (77.48%). It reported 19.194 decode and 16.563 delivered tokens/s under nominal 125 MHz scaling. The completed img03 trace uses a different RTL revision, 24/12 timing and observed MMIO intervals. Even within img03, substituting fifteen copies of position 6 undercounts the measured request by 1,158,354 clocks. Of that difference, 1,151,010 clocks are additional op11 attention service as the context grows. The three head opcodes have identical per-decode service at every position. The older local audit is `physical/roofline-r15-calibrated/audit.json`, SHA-256 `f39a4f2429f98e051b8e7b7f8b0741e985ae6a1ba0be5b68bb1b0fe5cb77fbfd`, under the campaign directory.

The next comparison should use the full 262,144-row op14 on the existing 166.667 MHz integrated head, followed by 200 MHz with the same absolute AXI service model. This single command takes 3,145,849 observed clocks per delivered output, 44.19% of decode wall. Its 178,258,608 accepted read bytes require 7.083 GB/s at 125 MHz, 9.444 GB/s at 166.667 MHz, and 11.333 GB/s at 200 MHz to sustain proportional speedup. Hold AR-to-first-R and paired-AW/final-W-to-B in nanoseconds at 192 ns and 96 ns, keep the same capped available read bandwidth across candidates, and observe four-port beat counts, wall time and the exact output token. This separates useful clock gain from a faster synthetic memory responder. For prompt latency, op17 is the largest of the three paths at 30.32% of prompt-to-first wall. [Measured command counts, bytes and clock rates](result.json)

## Reproduction

Use the standard Python library and the published archive at the pinned revision. The script verifies decompressed trace and MMIO file digests, all per-position PC sequences, startup, feedback and final duration. The same command accepts the original uncompressed run directory.

```sh
git worktree add --detach /tmp/img03-short16-trace c9e44e1f978a7596c35abc9ca2a3c600aed4aaa8
cd designs/gemma_decoder/tb/head_clock_share
python3 analyze.py /tmp/img03-short16-trace/designs/gemma_decoder/tb/ffn4/evidence/short16-lines1-24-12 | cmp - result.json
```
