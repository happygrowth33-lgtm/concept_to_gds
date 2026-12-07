# `expf` for the exact attention path

December 8, 2026. Local calculation only. No board, no Vivado.

Attention calls `expf` once per key per head, 72 × context times per token.
It was the one operator in `../exact/README.md` without a hardware recipe.

## Recipe

`expf_model.h` writes the routine that glibc 2.27 and later use (ARM optimized
routines `e_expf.c`; the board runs Ubuntu 22.04.5, glibc 2.35) as hardware
steps:

1. `z = x × (32 / ln 2)` in float64.
2. `k = round(z)`, `r = z − k`.
3. `s` = 64-bit table entry `k mod 32`, with `k / 32` added to its exponent.
4. `y = ((c0·r + c1)·r² + (c2·r + 1)) × s` in float64.
5. Round `y` once to float32.

Cost: five float64 multiplies, three float64 adds, one 32 × 64-bit table. Inputs
below −103.97 and −infinity return 0.

## Checked here

All 1,120,927,745 float32 inputs in [−104, −0], the only sign attention uses
(`sweep.json`):

| Comparison | Inputs that differ |
| --- | ---: |
| Fused multiply-add against separate multiply and add in step 4 | 0 |
| Model against float64 `exp` rounded once to float32 | 97,051 (0.0087%) |
| This Mac's `expf` against the model | 1,198,767 (0.107%) |

- The first row means the hardware does not need to know whether the board's
  glibc was compiled with fused multiply-add. The float32 result is the same.
- The third row means the Mac library is a different routine. The exact
  replay in `../exact` used the Mac `expf` on both sides, so it proves operator
  order only. On about 1 call in 1,000 the board value differs from the Mac
  value by one unit in the last place.

## Not checked

**The model has not been compared with the board's library.** The constants
and the table were written from the published algorithm, and the 0.0087% rate
against a correctly rounded result is the size expected of that algorithm, but
that is indirect. `board_probe.c` settles it: it is CPU only, needs no FPGA
image, runs every input in the range, and prints the number of differences.
Zero confirms the recipe. It needs board time, which the coordinator schedules.

The GELU table and the cosine/sine values also come from the board library.
They are data, not algorithms: dump them from the board runtime and load them.

## Files

`expf_model.h`, `table.inc` (generated, 32 entries), `sweep.c`, `sweep.json`,
`board_probe.c`.

Reproduce: `cc -O2 -ffp-contract=off -o sweep sweep.c -lm && ./sweep`
