# KV260 Gemma operator profile

| ID | Measurement |
| --- | --- |
| P1 | Reuse the frozen Gemma 3 270M Q8_0 full-model workload, output oracle, userspace 1.333 GHz clock, four-thread CPU and original board binary identities from gemma_board. Compare the original binary with a separately instrumented version. |
| P2 | Time the existing CPU graph barriers with one worker's monotonic clock, aggregate node durations by true source weight for Q, K, V, O, FFN gate/up/down and tied vocabulary output matrix. Retain remaining node time. Keep warm-up outside the measured phases. |
| P3 | Pair original and instrumented paths for two prompts, three rounds and 16 output tokens. Validate all input IDs, output IDs and bytes against the independent Ollama record. Preserve wall times, time-to-first-token and profiling overhead. |
| P4 | Report percentages relative to measured full-application wall time and each phase. Estimate upper bounds under explicit ideal speedups. Include CPU time outside the graph. Candidate selection must account for Q8 bytes and movement. No PL operation is part of this CPU profile. |
