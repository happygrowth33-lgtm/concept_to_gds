# KV260 FFN physical workload

The original firmware is `k26-starter-kits.bit.bin`. The model is the published Gemma 3 270M Q8_0 GGUF identified by `staged-hashes.txt`. Its storage was warmed by reading its complete SHA-256 before inference.

Primary inference uses the December 6 frozen warm benchmark with four Cortex-A53 workers and one request at a time. Its 6- and 28-token prompts each generate 16 greedy tokens. The per-round rate is 32 divided by the sum of the two application elapsed times, including tokenization, prefill, all decode steps and text delivery. Three rounds and the independent held-out prompt use exact Ollama IDs and delivered bytes. The model load, per-process one-token warm-up, kernel module loading and bitstream loading precede this interval.

The new CPU profiling branch runs on the physical processor with no FPGA offload, including no FPGA output projection. The profiler measures native FFN operations in a separate process for each prompt. Compare its enabled timer to its own disabled timer. For a projection with four cooperating threads, derive elapsed from the earliest start to latest completion. Summing elapsed over its four workers would count concurrent service more than once.

The historical two-port KHH1 reference uses the routed 213⅓ MHz clock. The proposed PFL1 paired comparison uses a single routed image with a 200 MHz KHH1 head and 125 MHz PFL1 prefill component. Only compare offload-enabled rates against offload-disabled rates from the same clock and runtime. Hardware use requires observed counters for every physical command, a verified numerical fixture, exact delivered tokens, and quiescence before restoring the original image. All metrics are for RAM-resident model inference with warm weights.
