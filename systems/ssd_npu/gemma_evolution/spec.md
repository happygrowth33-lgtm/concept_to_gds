# KV260 software evolution experiment

The frozen device is KV260 revB. The primary objective is elapsed prompt-to-local-delivery time for a batch-one full Gemma 3 270M Q8_0 request. The GGUF digest, decode limit, greedy convention, stopwatch, two search prompts, board frequency and timer boundary inherit gemma_board/contract.json. Decode runs four threads. The SD-backed model is memory-resident after a one-token BOS warm-up. This campaign evaluates runtime changes that could be deployed with the storage accelerator. It does not count software trials as new bitstreams or characterize SSD media service.

| ID | Acceptance and experiment rule |
| --- | --- |
| E1 | Start a single lineage at the measured four-thread CPU control. Each attempted genome is one new runnable configuration derived from the last promoted parent or Genesis. Archive parent SHA, candidate SHA, hypothesis and CLI usage, including failed proposals. |
| E2 | Re-run both sides on the same board, with the same executable, source weights, precision, 4-thread decode, prompt set and 16 output tokens. Alternate arm order by round and prompt. Run three paired rounds of both search prompts. |
| E3 | Reject on any model output inconsistency. Match every prompt ID (including BOS), generated token ID and delivered byte against independently generated fixed answers. Check one extra prompt on both arms outside the search objective. Do not expose its text, timing or answer to the proposer. |
| E4 | Each round compares 32 output tokens divided by the sum of both prompts' elapsed times. Promote only when the median of the three paired speed ratios is at least 1.03 and every ratio is greater than 1.00. This engineering screening rule does not establish statistical significance. |
| E5 | Only advance the champion git reference after passing E2–E4. Preserve rejected attempts as separate refs. Pass the current champion identity, measured profile and past outcomes to the next proposer. Stop a bounded invocation after its requested number of new attempts. |
| E6 | Keep actual model and tokenizer, timer, prompts and independent output oracle fixed. Search only sampler implementation, CPU-specific build, prefill threads, microbatch size and flash attention. Exclude manual feature changes between paired arms. |
| E7 | Archive raw wall times, modeled bytes/weights identity, binary hashes and observable provider token/cost metadata. Unknown meter values remain unknown. |
