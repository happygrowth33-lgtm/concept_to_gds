# gemma_head_u_lane: first-pass upper-bound lane for the two-pass LM head

Status: candidate at RTL-simulation fidelity. Not integrated, not routed,
not on a board. Baseline: commit `8f8311a` (R39 head). The frozen r2 release
is not touched; this design adds files only.

## Contract position

This is a separately versioned candidate (`nibble-filter-v0`). It makes no
claim of compatibility with the existing op 14. `gemma_resident_head/spec.md`
GHEAD-1 to GHEAD-4 fix 680-byte rows, a projection of every row, faults on
non-finite values and DMA completion; a two-pass head does not project
every row and reads a different layout, so it needs its own external
contract: the exact token, the lowest-index tie rule and the error rule
stated here and in the offline study. The high plane is derived, read-only
tensor data; its derivation from the validated GGUF tensor must be checked
by whoever stages it (out of scope here).

## Purpose

The exact resident head reads 680 B for each of 262,144 vocabulary rows.
The offline study `build/kv260-max-campaign/full-npu/head-filter-bound`
froze a two-pass candidate: a first pass over a 360 B row holding only the
high nibble of each weight computes an upper bound `U` of the row's exact
score `F`; a second pass evaluates exactly only rows whose `U` reaches a
threshold. This design is the first pass for one port: the high-plane
reader and unpacker, and the lane that produces `U` in the A53 kernel's
native float32 order.

## Out of scope, kept separate

- The complete two-pass op 14: threshold selection, survivor gather, the
  exact second pass and the fallback sequencing.
- Storing `U` for every row (PL memory or a DDR spill). The lane only
  presents each `U` on a ready/valid port.
- The embedding row lookup from two planes.
- The four-port merge. One lane serves one port's quarter of the rows.

## Definitions

`F(row)`: `gemma_q8_exact` on the 20 original 34-byte Q8_0 blocks.

High plane block, 18 bytes: bytes 0 and 1 are the block's binary16 scale,
little-endian, unchanged. Bytes 2 to 17 hold 32 high nibbles
`h_i = w_i >> 4` (arithmetic, so `h_i` is in −8 to 7): byte `2 + i/2`
holds `h_i` in bits 3:0 for even `i` and in bits 7:4 for odd `i`.
A row is 20 blocks, 360 bytes, rows back to back with no padding.

`U(row)`: the same kernel as `F` with each integer lane sum replaced by its
largest possible value given the high nibbles, when the block's scale
product is not negative, and by its smallest when it is negative. Because
the low part of a weight is in 0 to 15, this is the kernel applied to the
weights `u_i = 16·h_i + 15·[x_i > 0]` (scale product not negative) or
`u_i = 16·h_i + 15·[x_i < 0]` (negative), where `x_i` is the quantized
activation. `u_i` always fits a signed byte.

## Requirements

| ID | Requirement |
| --- | --- |
| U-1 | After `start`, the lane takes the activation as 20 blocks of 34 bytes in `act_beats` 128-bit beats, as `gemma_head_lane` does, and discards the padding. |
| U-2 | It then takes `rows` high-plane rows of 360 bytes as 128-bit beats, least significant byte first. |
| U-3 | For each row it presents `u_bits` = `U(row)` as binary32 with `u_id = base_id + row index`, in row order, under `u_valid`/`u_ready`. The value is bit-identical to the software definition, signed zero aside. |
| U-4 | The sign that selects the end of the lane sum is the XOR of the sign bits of the weight block scale and the activation block scale. |
| U-5 | `best_id`, `best_bits`: the row with the largest `U` in numeric order with signed zero canonical; on equal `U` the lowest index. |
| U-6 | `numeric_fault` is set and stays set if any activation or weight block scale has exponent 31, if a `U` has exponent 255, or if a row arrives beyond `rows`. The caller must then use the plain scan. No value is guaranteed after a fault. |
| U-7 | Any pattern of `beat_valid` gaps and `u_ready` stalls gives the same outputs as none. |
| U-8 | `gemma_q8_exact` and the HardFloat sources are instantiated unmodified. |
| U-10 | For any signed-byte weights and activations and finite binary16 scales, every exactly evaluated score, upper bound and lower bound is finite. Eight products span −130,048 to **+131,072**, attained at the upper end by eight (−128) × (−128) products. The scale magnitude is at most 65,504². Each rounded binary32 term has magnitude at most 562,400,331,825,152. Through ten RNE additions per parity lane and three pairwise reductions, every partial sum has magnitude at most 44,992,020,103,561,216. Both signs of zero have equal numerical score. The first pass checks every accepted activation and row scale, including rows later skipped. Exponent 31 raises U-6 independently of the resulting score. [Independent finite-domain proof and real RTL extremes](independent/README.md) |
| U-11 | `transport_fault` is set and stays set when an accepted beat carries `beat_error`. Values are not altered. The lane cannot see response errors that arrive without a beat, or errors of bursts issued by other parts of the head; see Integration obligations. |
| U-9 | Safety of the bound, `U(row) >= F(row)` for every finite row, is a property of the definition; the test checks it against the exact lane on real rows. |

## Integration obligations (not implemented here)

- A read response error on any burst issued for the command, first pass or
  gather, must fail the command even if it arrives after the winner is
  known. The reader must hold completion until every issued burst has
  returned its last beat.
- An accepted transport error on an issued transfer remains a command error through
  drain and fallback. The first pass cannot observe faults on low-plane transfers
  that the command never issues. A numeric fault invalidates the first-pass result;
  any full-scan fallback must apply its own exact numeric and transport checks.
- Take the threshold from an exact row score on the same immutable activation and
  tensor generation. Evaluate all rows with finite numeric `U >= T` and minimize
  the absolute vocabulary ID on equal exact scores, including ±0 and cross-port ties.
  Row IDs must stay in range. Check every high-plane scale before pruning, including
  on non-survivors. The exact lane retains its own non-finite check.

## Microarchitecture

`gemma_nibble_input` is `pfl_fused_input` with a record length that is 34
bytes while the activation loads and 18 bytes afterwards. The lane expands
each nibble to the byte `{h_i, {4{~(x_i[7] ^ flip)}}}`, where `flip` is the
XOR of the two scale signs, and feeds the unmodified `gemma_q8_exact`.
For `x_i = 0` the fill does not matter. One XNOR per weight is the whole
bound logic; the arithmetic is the exact lane's own.

Alternative considered: a separate bound datapath with 4-bit multipliers
and a per-lane constant. It would save multiplier area but would be a
second float order to verify. Rejected at this stage for U-8.

## Measurable targets

- Bit-identical `U` on real rows and on directed cases (U-3 to U-7).
- First-pass clocks per row at one beat per clock, against the plain lane
  on the same rows.
- Generic-LUT area against `gemma_head_lane`.

## Assumptions and open questions

- Activation scales from the quantizer are never negative; U-4 still
  covers it.
- The unpacker keeps the baseline's structure and logic depth. The faster
  unpacker of `head200-ready` is not applied here.
- Whether pass 1 and pass 2 share one `gemma_q8_exact` per port is an
  integration decision. This lane has its own instance.
