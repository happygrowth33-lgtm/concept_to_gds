# CPU acquisition

The startup diagnostic contains eight requests whose token IDs and delivered bytes match the frozen oracle. Six timed requests cover the three short/storage rounds. The measured rates span 1.030–2.571 delivered tokens/s. The board operator identified the starter image and a 1.333 GHz CPU setting at startup. An OS upgrade process occupied approximately one core and the first instrumented request exceeded its 100 s timeout. Clocks and system load were not sampled for every request. They do not qualify as the FFN speedup denominator. The seventh request exercises the held-out prompt. The eighth exercises the profiling client with its instrumentation disabled.

Run `python3 check_cpu.py cpu/startup-diagnostic.jsonl` from the live FFN archive to independently recalculate these values. Each timed round sums two application elapsed times and 32 delivered tokens. Pooled post-first-token throughput uses 90 outputs after the six first tokens.
