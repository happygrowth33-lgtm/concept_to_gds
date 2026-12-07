# Review of Codex's board rounding run and RoPE change

December 8, 2026. Read-only review of Codex's evidence plus local simulation.
I used no board and no Vivado, and wrote nothing outside `full-npu/`.

## Board run `build/kv260-gemma-dma-evolve/board/rounding-native-8/`

- Source hash in `source-target.sha256` equals `exact_board.cpp` here
  (37818d4f…). `linked.txt` shows the board's own `libllama.so` and
  `libggml*.so`. So it is the intended job against the intended library.
- Result (`board-8.json`), short prompt, 8 tokens:

| Operator | Values | Bit mismatches |
| --- | ---: | ---: |
| RoPE candidate 0 (unfused) | 299,520 | 47,236 |
| RoPE candidate 1 `fma(x0,cos,-(x1*sin))`, `fma(x0,sin,x1*cos)` | 299,520 | **0** |
| RoPE candidates 2, 3, 4 | 299,520 | 37,217 / 37,003 / 74,220 |
| Attention denominator, separate | 239,616 | 5,808 |
| Attention denominator, fused `fma(S,ms,vs)` | 239,616 | **0** |
| Q8 products (7 kinds), RMS norm, MUL, ADD, SCALE, GEGLU | 6,489,088 | 0 |

- Verdict: the two recipes are settled on the board. They are the ones the
  disassembly and the local GCC build predicted.

Limits of that run, none of which changes the verdict:

1. Only the short prompt and 8 tokens. The storage prompt and 128 tokens were
   not run on the board. The losing candidates miss by tens of thousands of
   values, so the choice is not in doubt, but the campaign's 128-token
   evidence for these two operators is still local (`exact-board/gcc-16.json`,
   16 tokens) plus this.
2. `GET_ROWS`: 16 nodes not checked. They are the non-Q8 row lookups, the same
   class skipped locally. 8,320 embedding values were checked, 0 mismatches.
3. `SET_ROWS` (288 nodes) and `CPY` (16) were counted but not compared in that
   program. They are compared in `../exact-store/` on the local build: 0
   mismatches.

## RoPE change in worktree `build/kv260-gemma-dma-evolve/rope-fusion`

- `designs/gemma_vector_ops/rtl/gemma_vector_ops.sv` there (0f14c7dd…) differs
  from `../rope-fix/rtl/gemma_vector_ops.sv` only in comments, line wrapping
  and the removed unused `COMBINE` state name. `mulAddRecFN.v` is identical.
- I simulated Codex's file with the original testbench on the board-form
  fixtures, both prompts, with and without stalls
  (`../rope-fix/evidence/codex-*.txt`): 0 mismatches in every opcode, RoPE
  0 of 23,040, 115,290 clocks. Output files are identical to those of my
  patched file.
- Carry over from `../rope-fix/README.md`: the RoPE table must be the board
  values (`board/tables2048`), not `vector-ops/build/rope-256.bin`. Yosys
  mapping grows by about 1,850 LUTs and 2 DSP48E2. No routed timing exists for
  the fused stage.

## Not reviewed

Codex's Gen1 bitstream launch and performance experiment, and any attention
RTL change beyond what `../HANDBACK.md` lists.

## Later the same day

- Commit `3f98cc6` in worktree `rope-fusion` contains exactly the file I
  simulated (0f14c7dd…), so the simulation result above applies to the commit.
- Worktree `ffn4-exact` still holds the unfused file (bab61419…) at the time of
  writing. A build from it would not have the board's RoPE rounding until
  `3f98cc6` is merged.
- Codex started `exact_board2.cpp` on the board for both prompts and 128
  tokens (`build/kv260-gemma-dma-evolve/board/rounding-native-128/`). Its
  `inputs.sha256` matches my two source files. No result file yet.

## Second board job, first prompt (partial file)

`build/kv260-gemma-dma-evolve/board/rounding-native-128/first-prompt.partial`
(b0948bd9…), short prompt, 128 tokens, on the board against the board library:

| Operator | Values | Bit mismatches | Nodes not checked |
| --- | ---: | ---: | ---: |
| RoPE candidate 1 | 3,064,320 | 0 | 0 |
| RoPE candidates 0, 2, 3, 4 | 3,064,320 | 606,130 / 443,940 / 444,912 / 888,852 | 0 |
| Attention denominator, fused | 2,451,456 | 0 | 0 |
| Attention denominator, separate | 2,451,456 | 119,464 | 0 |
| `SET_ROWS` float32 to FP16 | 1,225,728 | 0 | 0 |
| `CPY` float32 to FP16 | 4,194,304 | 0 | 0 |
| `GET_ROWS` Q8 embedding and float32 | 248,960 | 0 | 0 |
| Q8 products (8 kinds incl. head), RMS norm, MUL, ADD, SCALE, GEGLU | 79,095,808 | 0 | 0 |

With the chosen candidates that is 90,280,576 compared values, 0 mismatches,
no node kind unchecked, `not_modelled_nodes` empty. The three limits of the
first run are closed for the short prompt. The storage prompt was still
running when this was written.

## Second board job, complete

`build/kv260-gemma-dma-evolve/board/rounding-native-128/board2-128.json`
(65ccdbe7…). `job.log` shows both input hashes verified on the board, start
22:10:23 and end 22:35:55 UTC on December 7. `linked.txt` shows the board
libraries (`libggml-cpu.so` 51329094…, the same file as in the first run).

| Prompt | Prompt tokens | Generated | Values compared with the chosen recipes | Bit mismatches | Nodes not checked |
| --- | ---: | ---: | ---: | ---: | ---: |
| short | 6 | 128 | 90,280,576 | 0 | 0 |
| storage | 28 | 128 | 98,663,808 | 0 | 0 |

Storage prompt detail: RoPE candidate 1 0 of 3,571,200 (candidates 0, 2, 3, 4:
711,364 / 518,901 / 521,683 / 1,040,584), fused denominator 0 of 2,856,960
(separate: 141,627), `SET_ROWS` 0 of 1,428,480, `CPY` 0 of 4,194,304, all
`GET_ROWS` 0 of 263,040. `not_modelled_nodes` is empty for both prompts. The
short-prompt numbers equal the partial file above.

Verdict: on the board, against the board library, every data-producing node
of the Gemma graph is reproduced bit for bit by the recipes in this directory
tree, for both pinned prompts and 128 generated tokens: 188,944,384 values,
0 mismatches. The three limits of the first run are closed.

Still outside this evidence: contexts beyond 156 tokens on the board (the
700-token run in `../exact-long` is local and used the unfused build), cache
rows being overwritten past the 512 window, and any RTL other than the RoPE
file reviewed above.
