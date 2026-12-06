# Physical KV260 Gemma results

The Q8D1 design produced exact first-layer query projection results on K26 silicon. Six full-model runs returned the same 16 token IDs and delivered bytes per prompt as the independent Ollama oracle. The paired CPU-only control was faster in every round. Keep the CPU implementation for the tested serving configuration.

| Round | CPU + PL tokens/s | Matched CPU tokens/s |
| --- | ---: | ---: |
| 1 | 6.2746 | 8.7718 |
| 2 | 2.7785 | 8.7320 |
| 3 | 6.2531 | 8.7677 |
| Median | **6.2531** | **8.7677** |

Each rate pools 32 delivered tokens across two fixed prompts, measured from tokenization through final byte delivery. The median rate fell 28.68%. Round 2 includes a 2.388 s short-prompt prefill, compared with 0.217 s in the other PL-enabled rounds. Prefill runs on the CPU for these prompts. The cause of the round-2 outlier is unresolved.

The 100 MHz target used the same Q8_0 GGUF, Cortex-A53 threads (4), CPU library, prompts and physical board for both arms. Arm order alternated by round. A live status read showed the userspace CPU governor at 1,333,333 kHz. The starter image was restored.

Each PL process measured 16 projection rows: one untimed warm-up plus 15 timed single-token model updates. The first output token comes from CPU prompt prefill. Each row generated 20 physical dot32 blocks and the PL counter reached 320 for every process. Independent qualification checked 1,280 signed partial sums and 16 complete rows bit-for-bit. The timed runs consumed the PL result in the live model and disabled the qualification-only checker.

The median of six process-average row times was 49.20 ms. That span covers Linux GPIO transport, acknowledgments and scale/reduction, including the warm-up row. Each 640-element row issued 420 CSR transfers for 20 blocks. Retain the Q8 reference as a regression oracle for a batched DDR-to-PL matrix-vector candidate with weight reuse, then repeat the paired full-model test. Fabric arithmetic latency and a bandwidth ceiling for an optimized interconnect were not measured here.

Each round has a dashboard JSON record and a digest-linked log with both prompts, IDs, elapsed times, matched controls, hardware counters, qualification and the external oracle. See [the loader transcript](loader.log), [deployed runtime hashes](runtime.sha256), [raw capture hashes](raw-sha256.json), [physical build reports](../fpga/README.md) and [the reproduction instructions](../../README.md). Full stderr and per-run JSON are retained locally in `build/q8dot-port/pl-q8dot.GG28hulI` of the experiment worktree and under `/home/ubuntu/gemma-kv260/pl-q8dot.GG28hulI` on the board.
