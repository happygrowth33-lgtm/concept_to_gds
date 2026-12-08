# Board four-arm diagnostic (heldout-diag02) against the offline probe

December 8, 2026, Claude. Local only, no board. Board files read from
`build/kv260-gemma-dma-evolve/board/hybrid-img02-launch/heldout-diag02/result/`
(`none`, `multi`, `b1`, `all`). Machine-readable result:
`diag02-compare.json` (per arm, per field, with the board log hashes).
Script: `compare_diag.py`. The oracle is the fixed A53 and Ollama sequence
`506 1550 236761 108 818 2307 563 506 1463 529 506 7948 236761 108 818 1550`.

## Result

**The probe reproduces all four board arms.** 68 of 68 head decisions are
bit-identical in first, second, lead score and runner score. 8,564 of 8,568
block-projection input hashes are identical. The four that differ are
isolated and do not propagate.

| Arm | Board output equals oracle | Probe output equals board | Head decisions bit-identical (warm-up + generated) | Projection inputs identical (warm-up + generated) |
| --- | --- | --- | --- | --- |
| `none` (A53 body) | yes | yes | 1/1 + 16/16 | 126/126 + 2,014/2,016 |
| `multi` (Q40 where batch > 1) | yes | yes | 1/1 + 16/16 | 126/126 + 2,015/2,016 |
| `b1` (Q40 where batch = 1) | yes | yes | 1/1 + 16/16 | 126/126 + 2,016/2,016 |
| `all` | **no, 496 at index 7** | yes | 1/1 + 16/16 | 126/126 + 2,015/2,016 |

The probe arms use the board's own selection rule (by batch size), a
single-token warm-up forward and a memory clear, as the board client does.

## Per field

Head decision fields, each arm, warm-up and 16 generated positions:

| Field | none | multi | b1 | all |
| --- | --- | --- | --- | --- |
| `first` | 17/17 | 17/17 | 17/17 | 17/17 |
| `second` | 17/17 | 17/17 | 17/17 | 17/17 |
| `lead_q40` | 17/17 | 17/17 | 17/17 | 17/17 |
| `runner_q40` | 17/17 | 17/17 | 17/17 | 17/17 |
| `token` | 17/17 | 16/17, see below | 17/17 | 17/17 |
| `radius_q40` | not modelled | not modelled | not modelled | not modelled |

`FC_DIAG_BODY` fields, 2,142 lines per arm: `tensor`, `B` and `selected`
equal on every line in every arm. `first` equal on every line. `act_fnv`
and `last` differ only on the lines listed under Differences.

## The uncertified eighth `multi` decision

At generated index 7 the board's `multi` arm prints `token=-1`: the Q40 head
did not certify and the native head decided. Board: first 506, second 496,
margin 5,823,154,848 (0.00530 logits), radius 3,875,210,804. The probe's
lead and runner scores are bit-identical to those. Its float head, which
is what the fallback uses, gives 506 over 496 by 0.00529. The board
delivered 506. So the one `token` mismatch in the table is the board's
marker, not a different token. This is the +0.0053 case predicted in
`README.md` before the board run.

`b1` at index 7: board margin 0.03834 logits, certified, 506; probe
identical. `all`: 496 over 506 by 0.03453; probe identical.

## Warm-up

The warm-up decision (184 over 198) matches in all four arms, including
the two different score pairs: `none` and `multi` share one (the warm-up
has batch 1, so it is A53 arithmetic in both), `b1` and `all` share the
other. All 126 warm-up projection inputs match in every arm.

## Differences

| Arm | Line | Forward | Projection | Field | Next line |
| --- | ---: | --- | --- | --- | --- |
| none | 780 | decode 5 | `blk.3.attn_output`, batch 1 | `act_fnv` | equal |
| none | 2040 | decode 15 | `blk.3.attn_output`, batch 1 | `act_fnv`, `last` | equal |
| multi | 220 | prompt | `blk.13.attn_output`, batch 19 | `act_fnv` | equal |
| all | 220 | prompt | `blk.13.attn_output`, batch 19 | `act_fnv` | equal |

All four are the input of an attention output projection, which is the
attention operator's result. Every later hash in the same run is equal
again, because the projection quantizes its input to 8 bits and the
difference does not survive that. My reading, not verified: last-bit
differences from the cosine/sine values or the value path, which are still
this Mac's library values (`README.md`, unknowns). They change no decision.

## What this adds, and what it does not

- The match is now at every block projection input, not only at the head.
- The A53 arm is confirmed too: the local board-form runtime equals the
  board's native path at 2,140 of 2,142 projection inputs and all 17
  decisions. The fixed oracle stays valid and was not changed.
- This is the Q40 hybrid image only. The exact resident path is a
  different arithmetic and was not run or modelled here.
- Still open: the four attention-output differences are unexplained in
  detail; `radius_q40` and the certification rule are not modelled; one
  held-out prompt.
