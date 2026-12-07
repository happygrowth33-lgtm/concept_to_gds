# Native Cortex-A53 rounding receipt: fused RoPE and attention denominator

Archived December 8, 2026 from `build/kv260-gemma-dma-evolve/board/rounding-native-8`.
This entry records evidence only. Archiving used no board access, Vivado or RTL.
The run itself is a CPU-only job on the KV260 and exercises no programmable logic.

## Result

`exact_board.cpp` replays every arithmetic operator of the pinned llama.cpp
graph in scalar form and compares all 32 bits against the board's own runtime.
RoPE and the attention denominator are replayed once per candidate recipe.

| Row | Nodes | Words | Bit mismatches |
| --- | ---: | ---: | ---: |
| RoPE candidate 1: `out0 = fma(x0, cos, −(x1·sin))`, `out1 = fma(x0, sin, x1·cos)` | 288 | 299,520 | 0 |
| Attention, denominator candidate 1: `S = fma(ms, S, vs)` | 144 | 239,616 | 0 |
| Q8_0 products (Q, K, V, output, gate, up, down, head) | 1,016 | 3,690,880 | 0 |
| RMS norm, multiply, add, scale, GEGLU, embedding rows | 2,336 | 2,806,528 | 0 |
| **Selected, each node counted once** | **3,784** | **7,036,544** | **0** |

Short prompt, 6 prompt tokens, 8 generated tokens, prompt processing included.
[`summarize.py`](summarize.py) derives the total in [`summary.json`](summary.json)
from the raw receipt [`board-8.json`](board-8.json). It selects one candidate
per operator and leaves out the empty `ROPE` and `FLASH_ATTN_EXT` placeholder
rows, so no node contributes twice.

Rejected on the board, same nodes and words as the selected candidates:

| Candidate | Bit mismatches |
| --- | ---: |
| RoPE 0, two rounded products per output | 47,236 of 299,520 |
| RoPE 2, 3, 4 | 37,217, 37,003, 74,220 |
| Denominator 0, separate multiply and add | 5,808 of 239,616 |

The operand trace of the runtime binary predicted candidate 1 for both before
the run. The peer's analysis is preserved in the working tree at
`build/kv260-max-campaign/full-npu/exact-board/README.md`
(SHA-256 `e859ed6b76e3016a8b9f381b571d9686d79ade3b7444f145f4d47148444ffdce`).

## Exceptions in the receipt

- `GET_ROWS`: 8 nodes compared, 16 nodes not checked. These are the integer
  row lookups the replay does not model.
- Not modelled: 288 `SET_ROWS` (K/V FP16 store) and 16 `CPY` (mask copy) nodes.
  The peer checked that store separately on a local build only.
- `run.log` holds llama.cpp load and context messages. It contains no
  `forward failed`, `model load failed` or usage message from the program, and
  the JSON receipt is complete. The process exit status was not captured.
- `run.log` is kept out of Git like other full logs: 422,061 bytes, 6,672 lines,
  SHA-256 `e0ce771409912e67ab87e0ce9efa2301e113e86641b7f3e01e79c4f2e8a84fcd`.

## Provenance

| Item | SHA-256 | Local link |
| --- | --- | --- |
| Model on the board, `model.gguf` | `e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881` | Equals the pinned Gemma 3 270M Q8_0 file in [`../../exact/inputs.sha256`](../../exact/inputs.sha256) and `model_and_tokenizer_sha256` of the `gemma_board` contract. |
| `exact_board.cpp` compiled on the board | `37818d4f1362ee0ecfa6c69b7a3c3c0ded69c2df7b60861860232cb3fdf7015b` | Byte-identical copy: [`exact_board.cpp`](exact_board.cpp). |
| Board-built `exact_board` executable | `a6ef1b88cf70484095b25f3a80000889a16e8c02d04b23e71b23add7d2b7b711` | Not archived. |
| `libllama.so`, `libggml-cpu.so`, `libggml-base.so`, `libggml.so` in `bulk-v1/khh1` | `54b95d6b…`, `51329094…`, `fb052f04…`, `0758b3be…`, full values in [`source-target.sha256`](source-target.sha256) | All four equal the delivered KHH1 runtime in [`khh1-img-01-aarch64.sha256`](../../../../../kv260_max_campaign/delivery/khh1-img-01-aarch64.sha256). [`linked.txt`](linked.txt) shows the loader resolved exactly these files. |
| llama.cpp headers | `llama.h` `a69f04153dfa909f85922b54c72b91ae332740bf9dd9c0d1aaf23956d9ff43ee`, `ggml.h` `96c3a7f187f8dd737d565a4b42a5e9eb88a7703d54c2e99cdf09369e7ffe691b` | Hashes of the local pinned tree `build/kv260-gemma-board/build/local/src`, revision `5f7e166cbf7b9ca928c7fad990098ef32358ac75` per the `gemma_board` contract. |

Gaps in this provenance:

- The downloaded directory has no hash of the headers used on the board, no
  compile command and no compiler version. The header hashes above describe
  the local pinned tree. That the board build used the same headers is the
  peer's instruction, not a measured fact.
- The disassembly that predicted the result read `libggml-cpu.so` from
  `runtime.tgz` (`8521116d…`). The run linked the KHH1 build (`51329094…`).
  The receipt qualifies the KHH1 library.
- No boot ID, kernel, governor, affinity or thermal record came with the run.
  The receipt is a bit comparison, not a timing result, and supports no
  throughput claim.
- Board working directory, no longer needed for the hashes above:
  `/home/ubuntu/gemma-kv260/dma-evolve-v1/exact-board.8ZiJVh9h`.

## Distinction from the earlier Apple runs

| Run | Host and reference library | Scope | Words | Mismatches | Recipe that matches |
| --- | --- | --- | ---: | ---: | --- |
| [`../../exact`](../../exact/README.md) | Apple M1, static library built with `-ffp-contract=off` | short and storage, 16 and 128 tokens | 210,182,144 | 0 | unfused RoPE and denominator |
| [`apple-long-700.json`](apple-long-700.json) | Apple M1, same library | storage, 700 tokens, context 727 | 463,057,280 | 0 | unfused |
| [`mac-8.json`](mac-8.json) | Apple M1, same library, same program as the board | short, 8 tokens | 7,036,544 | 0 with candidate 0 for both | unfused. Candidate 1 fails: RoPE 47,321, denominator 4,893 |
| [`gcc-16.json`](gcc-16.json) | Apple M1, runtime rebuilt with GCC 15 and the board options | storage, 16 tokens | 20,394,368 | 0 with candidate 1 for both | fused |
| **[`board-8.json`](board-8.json)** | **KV260 Cortex-A53, KHH1 shared libraries, glibc** | **short, 8 tokens** | **7,036,544** | **0 with candidate 1 for both** | **fused** |

The Apple long runs establish operator order, the 512-position window mask and
long contexts against a contraction-off library. They do not establish the
board's rounding: the same program on the same 7,036,544 words selects the
opposite candidates on the two hosts. The board receipt establishes the
rounding on the target, for one short prompt and 8 tokens only. Neither result
substitutes for the other.

## Still open

- Storage prompt, contexts above 13 positions, the 512-position window and
  long generations have no native receipt.
- Attention fixtures and RTL results measured against the unfused recipe need
  the fused form. The RoPE RTL patch from the same peer is not applied here.
- No RTL, resource, timing or tokens/s figure follows from this entry.

Reproduce the summary: `python3 summarize.py board-8.json 1 1`.
