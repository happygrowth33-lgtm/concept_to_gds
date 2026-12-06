# Software shadow of fixed-point layer-0 projections: results

Run on December 6, 2026 on the local CPU. No board, no Vivado. Requirements
and method are in [spec.md](spec.md). `./run.sh` rebuilds and reruns
everything and writes [results.json](results.json) from [raw.json](raw.json).
Output of the last run: [check.log](check.log).

## Can the execution path be substituted?

Yes. The evaluation callback of the pinned llama.cpp runs after each selected
`MUL_MAT` node and before its consumers, so the fixed-point result was
written into the node's output buffer and the unchanged runtime continued
from it. The single-layer propagated-error fallback was not needed.

Two checks support this:

- **The overwrite reaches the output.** Writing zeros to the gate and Q
  results at the same point changed all 262,144 logits of the first decode
  step on both prompts (largest change 2.33 and 1.32).
- **The shadow is the RTL arithmetic.** On the short prompt's first decode
  graph, the count of float32-identical values and the largest difference
  from the CPU equal the RTL study in `../projections` for all five matrices
  (gate 592 of 2,048, up 575, Q 265 of 1,024, K 76 of 256, V 66).

## Result

Two prompts, 16 greedy tokens each, 15 substituted decode steps per run.

| Mode | Tokens equal baseline | Logits changed | Largest logit change | First changed step | Smallest top margin |
| --- | --- | ---: | ---: | --- | ---: |
| short, FFN gate and up | 16 of 16 | 0 of 4,194,304 | 0 | none | 0.1190 |
| short, Q, K and V | 16 of 16 | 2,097,149 | 0.489 | 8 | 0.0179 |
| short, all five | 16 of 16 | 2,097,149 | 0.489 | 8 | 0.0179 |
| storage, FFN gate and up | 16 of 16 | 0 of 4,194,304 | 0 | none | 0.1327 |
| storage, Q, K and V | 16 of 16 | 1,835,002 | 0.616 | 9 | 0.1327 |
| storage, all five | 16 of 16 | 1,835,002 | 0.616 | 9 | 0.1327 |

Baseline smallest margins are 0.1190 (short) and 0.1327 (storage).

- **Token IDs were unchanged in every mode on both prompts.**
- **FFN gate and up: every logit stayed bit-identical.** The injected values
  differed from the CPU in 69% to 74% of 30,720 values per matrix, by at most
  1.9e-6. The float input of the down projection differed in all 15 graphs,
  but its Q8_0 requantization was identical in all 15, so the difference
  stopped there.
- **Q, K and V: not logit-preserving.** Injected values differed by at most
  3.1e-5. The requantized input of the attention output projection flipped
  once on the short prompt (step 8) and twice on storage (from step 9). From
  that step on, nearly every logit changed, by up to 0.49 and 0.62.
- **The margin moved by as much as the margin itself.** Under Q, K and V the
  top-two margin changed by up to 0.149 (short) and 0.189 (storage). On the
  short prompt it fell to 0.018 at step 14, from 0.119 in the baseline. The
  token survived, but this is not a safe distance.

## What this supports

1. A fixed-point substitution of Q, K and V cannot be called exact. Its
   output can differ from the CPU in the logits, and a token change on other
   prompts is plausible given the margin movement seen here.
2. The FFN result is exact on these 30 steps only because the next
   requantization absorbed the difference. A larger difference or a value
   near a rounding boundary would pass through, as it did for Q, K and V.
   It is an observation, not a guarantee.
3. Neither path has a certificate like the output head. Intermediate
   kernels need the CPU's float32 order bit for bit, or a different
   acceptance definition, which this task does not change.

## Scope

- Layer 0 only, decode graphs only. The prompt graph, the other 17 layers
  and the output head are the original runtime.
- Two prompts and 16 tokens each. No claim about other prompts or lengths.
- The baseline is the local CPU build (`armv8-a`, no fused multiply-add) with
  the same callback observing and changing nothing. Its token IDs equal my
  earlier local capture, which matched the board's reference IDs. Bit-level
  agreement between this runtime and the board's PS is a separate question
  and is not tested here.
- The injected value is the fixed-point result rounded once to float32.
- No timing, token rate or board statement follows from this run.

## Files

- [spec.md](spec.md): requirements SH-1 to SH-11
- [shadow.cpp](shadow.cpp): the substitution program
- [run.sh](run.sh), [check.py](check.py): build, run and checks
- [raw.json](raw.json): per-step tokens, margins and logit differences
- [results.json](results.json): checked summary
- [inputs.sha256](inputs.sha256): model, libraries, prompts and source hashes
- `shadow.log`: llama.cpp load log
