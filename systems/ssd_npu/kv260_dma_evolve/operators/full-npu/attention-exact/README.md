# Exact attention model and fixtures

December 8, 2026. Local only. No board, no Vivado. Written for the attention
RTL work in `build/kv260-gemma-dma-evolve/full-attn`, which I read but did not
edit.

## What is here

- `attention_exact.h`: one query head against a list of unmasked FP16 keys and
  values, in the exact operation order of the pinned flash kernel. Plain C,
  own FP16 conversions, no library call except the exponential that the
  caller passes in.
- `fixtures-short.bin`, `fixtures-storage.bin`: 72 records each. Layers 0 to
  17 at single-token decode steps 1, 8, 64 and 127. Each record has the four
  query heads, the unmasked keys and values, the runtime output and the model
  output with the glibc exponential.
- `read_fixture.py`: reader and layout, standard library only.

## Result

| Prompt | Attention queries | Values | Model differs from runtime (same exponential) | Values that change with the glibc exponential |
| --- | ---: | ---: | ---: | ---: |
| short | 2,394 | 2,451,456 | 0 | 10,503 (0.43%) |
| storage | 2,790 | 2,856,960 | 0 | 12,430 (0.44%) |

All queries of both 128-token runs, prompt processing included.

## What it means for the attention RTL

- **The reference must be the flash kernel.** The acceptance capture in
  `full-acceptance/.../capture_native.cpp` disables flash attention. That
  graph uses a different float32 kernel without the FP16 accumulator, so an
  RTL that follows the flash rounding cannot match it closely. Against the
  flash kernel the exact model has zero error, so the acceptance can be
  bit equality in place of the 1e-5 tolerance.
- **A capture from this Mac is not the board's answer.** With the glibc
  exponential 0.43% of attention outputs differ in the last bits from this
  runtime. The fixtures therefore carry both outputs. Which one the board
  produces depends on `../expf/board_probe.c`, which has not been run.
- The recipe needs float32 fused multiply-add for Q·K and for the value
  update, and a round to FP16 on every value update. Integer approximations
  of the exponential will not be bit exact.

## Limits

- Context up to 155 tokens. The 512-token window mask of the local layers
  and long contexts were not exercised.
- Keys are stored in unmasked order. The mask logic itself is not modelled.
- The model's FP16-to-float32 conversion is confirmed only through the zero
  mismatch count. Float32-to-FP16 was also compared directly with the
  runtime's conversion on every query value: 0 differences.
- No RTL was run against these fixtures.

Reproduce: build `dump.cpp` as in `../exact/run.sh`, then
`./dump MODEL 128 "PROMPT" fixtures.bin 1 8 64 127`.
