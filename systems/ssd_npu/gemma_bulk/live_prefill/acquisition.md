# KV260 FFN physical workload

The original firmware is `k26-starter-kits.bit.bin`. The model is the published Gemma 3 270M Q8_0 GGUF identified by `staged-hashes.txt`. Its storage was warmed by reading its complete SHA-256 before inference.

Primary inference uses the December 6 frozen warm benchmark with four Cortex-A53 workers and one request at a time. Its 6- and 28-token prompts each generate 16 greedy tokens. The per-round rate is 32 divided by the sum of the two application elapsed times, including tokenization, prefill, all decode steps and text delivery. Three rounds and the independent held-out prompt use exact Ollama IDs and delivered bytes. The model load, per-process one-token warm-up, kernel module loading and bitstream loading precede this interval.

The new CPU profiling branch runs on the physical processor with no FPGA offload, including no FPGA output projection. The profiler measures native FFN operations in a separate process for each prompt. Compare its enabled timer to its own disabled timer. For a projection with four cooperating threads, derive elapsed from the earliest start to latest completion. Summing elapsed over its four workers would count concurrent service more than once.

The historical two-port KHH1 reference uses the routed 213⅓ MHz clock. The proposed PFL1 paired comparison uses a single routed image with a 200 MHz KHH1 head and 125 MHz PFL1 prefill component. Only compare offload-enabled rates against offload-disabled rates from the same clock and runtime. Hardware use requires observed counters for every physical command, a verified numerical fixture, exact delivered tokens, and quiescence before restoring the original image. All metrics are for RAM-resident model inference with warm weights.

## Thread scheduling on the December 8 board

During an Ubuntu package upgrade this four-core board delivered widely varying default-threadpool times. A separately pinned four-worker client, binding one worker to each available CPU and setting ggml polling to zero, generated all 16 exact short-prompt tokens in 4.198 s on the CPU. A 50% polling pinned pool took 4.404 s. The unpinned scheduling probe did not finish its 65 s process timeout. Model loading and one warmup are outside those application times but inside the process deadlines. The original scheduling attempt and each pinned result are archived separately. Ancillary OS activity was left in place.

The pinned client and its reproducible build are in the worker profile branch at commit `30ed621`. All new physical A/B arms use the same pinned client and shared libraries. The CPU arm disables the output-head hook. The KHH1 arm enables it. In the combined-image comparison both arms enable KHH1 and differ only in layer-0 prefill FFN offload. Each successful timed sample requires the independent output IDs and bytes, full expected head counters and zero fallback. The full raw signed FFN trace is collected only during qualification.
