# Which Gemma operation belongs in programmable logic?

On the physical KV260 the **vocabulary projection (LM head) consumed 46.27 ms per decode forward**, or 53.53% of the time between decoded tokens. It accounted for 40.90% of complete two-prompt application time. The three feed-forward projections together accounted for 32.63% of application time. During prefill the three feed-forward projections took 294.39 ms per prompt on average, so optimizing prompt latency has a different priority from optimizing sustained decode.

| Operation | Prefill ms per prompt | Decode ms per next-token forward | Fraction of application wall |
| --- | ---: | ---: | ---: |
| LM head | 46.24 | 46.27 | 40.90% |
| FFN gate | 98.22 | 6.69 | 10.97% |
| FFN up | 98.26 | 6.71 | 10.99% |
| FFN down | 97.90 | 6.35 | 10.68% |
| Attention Q | 52.18 | 3.45 | 5.74% |
| Attention K | 13.34 | 0.90 | 1.48% |
| Attention V | 13.16 | 0.89 | 1.47% |
| Attention output projection | 51.49 | 3.27 | 5.56% |
| Other graph nodes, including attention over KV | 30.28 | 6.61 | 7.15% |
| Outside graph nodes | 4.49 | 5.30 | 5.06% |

Each column sums time over the full model. The prefill column averages the fixed six- and 28-token prompts. Its boundary is the prefill forward call; first-token sampling follows. The decode column starts after delivery of the first token and covers the ensuing 15 forwards. Application shares include tokenization, prompt evaluation, all 16 output tokens and local delivery. The last row's application share includes initial token selection. Its prefill and decode columns only count residual wall time within those phases.

## Candidate and measurable threshold

Keep the complete row-major Q8_0 vocabulary matrix in PL-accessible DDR. Supply the actual activation vector from the live decoder, stream the weight rows in long bursts, compute each row's Q8 dot product and apply the correct scale for every block of 32 elements. Return the logits or, for this frozen greedy-only contract, perform exact top-1 reduction and return its token ID. Agreement must include numeric accumulation and the lowest-index tie rule. A storage-oriented deployment should load weights once from its backing store, map DDR for the device, and measure separate cold-load and warm-inference rates.

The measured matrix has 262,144 rows, 640 columns and 178,257,920 stored weight bytes. Beating the CPU's 46.27 ms/operator requires more than **3.85 GB/s** of effective weight bandwidth and **3.63 GMAC/s** at batch one, including scale and transfer overhead. A single hypothetical 128-bit AXI port at 200 MHz delivers at most 3.2 GB/s before stalls. Use a sustained on-board burst benchmark on the actual ports as the next gate. For a 2× operator target the minimums rise to 7.71 GB/s and 7.25 GMAC/s.

Starting from the paired CPU median of 8.901 tokens/s and the measured application fraction of 0.4090, doubling LM-head speed yields **11.19 tokens/s** under Amdahl's model. Removing its full latency yields an ideal upper bound of **15.06 tokens/s**. These estimates credit only the timed matrix operation. They assume other costs stay fixed and exclude new deployment, coherency and transfer overhead. A fused greedy reduction may change the measured outside-graph cost and requires a fresh end-to-end benchmark.

## Evidence and replay

The board ran the original four-thread client and a separately instrumented build in alternating order for three rounds per prompt. All 12 application outputs exactly matched the independently generated Ollama token and byte oracle. The original client and shared-library hashes matched the [archived baseline](../gemma_board/evidence/board.txt). The respective median rates were 8.901 and 8.823 output tokens/s. The median paired application latency overhead was 0.89%. Six profiled requests account for six prefill graphs and 90 decode graphs. Each forward contains one vocabulary GEMV and 18 of each other named projection. Instrumentation used the existing CPU graph barriers, monotonic timestamps on worker zero and post-graph weighting. Synchronization and worker imbalance are included. Weight byte counts express logical tensor volume; external DDR transactions were not observed.

Use the pristine llama.cpp pin and ARM toolchain from the [board contract](../gemma_board/spec.md), then run `./build.sh /path/to/llama.cpp /new/build/directory`. On the board, keep the original `cpu/` and `model.gguf` under `~/gemma-kv260/`. Copy the new client and shared libraries into `~/gemma-kv260/op-profile-v1/runtime/` and place `measure.py` with the [Ollama oracle](../gemma_board/evidence/ollama.json) one directory above it. Run `python3 measure.py > runs.jsonl` on the board. From this directory `python3 analyze.py` recomputes the shares and upper bounds from the archived measurements.

[Raw board records](evidence/runs.jsonl) · [Phase shares and estimated ceilings](evidence/profile.json) · [Frozen profile contract](spec.md)
