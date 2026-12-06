# FFN-FIX1: timing repair of the dense Q8_0 projection engine

Written December 7, 2026, before the RTL. Scope is the engine inside
`projections_parallel` (`LANES=4`, one 128-bit stream per engine). No Vivado
and no board run belongs to this directory.

## Problem being repaired

Previous out-of-context run `khh2-ooc-proj4-registered-01` (four engines,
registered shell), kernel-internal paths:

| Clock | Setup slack | Hold slack | Worst setup path | Worst hold path |
| --- | ---: | ---: | --- | --- |
| 125 MHz | +0.392 ns | −0.083 ns | `count_reg[3]` → `bytes_reg[212]/D` | `bytes_reg[41]` → `act_values` RAM data input |
| 200 MHz | −2.608 ns | −0.083 ns | same | same |

The 200 MHz setup path is 7.533 ns, of which 6.365 ns (84%) is routing over
six LUT levels. It is the byte gearbox: a 7-bit fill count is compared,
reduced by 34 and then steers a variable-position insert into a 512-bit
register. The hold path is the same wide register driving the distributed
RAM write data directly.

## Requirements

| ID | Requirement |
| --- | --- |
| FIX1-01 | Top `projections_parallel`, its ports and parameter `LANES` are unchanged. `projections_parallel.v` and `kv_q8_block.v` are byte-identical to the originals. |
| FIX1-02 | Stream format is unchanged: 43 activation beats (20 blocks of 34 bytes, 8 pad bytes), then `rows` × 680 weight bytes in 16-byte beats, padded once to a beat at the end. Block = little-endian binary16 scale, then 32 signed bytes. |
| FIX1-03 | Numeric result is unchanged: signed Q24.40 row value, sum of 20 block terms each floored at LSB 2^-40, same flags. Every output of every original fixture equals the original RTL output and the independent oracle bit for bit. The arithmetic stages after the block register are copied without edits. |
| FIX1-04 | Each engine accepts exactly 43 + ceil(rows × 680 / 16) beats per command. `beats_in`, `rows_done`, `m_index` order, `busy` and the one-cycle `done` behave as in the original spec (PROJ-04). |
| FIX1-05 | Gearbox: no variable shift and no fill-count arithmetic in the data path. Destination byte and block are a static function of a registered beat phase. At most one LUT level between the staged input beat and a block-buffer flip-flop. |
| FIX1-06 | `s_ready` is a flip-flop output. `s_data` and `s_valid` are captured in a local stage register before any wide fanout. |
| FIX1-07 | Activation store: write data, write address and write enable come from one dedicated register stage used for nothing else. The read address is a flip-flop, and the read data is registered in the same cycle as the weight block it belongs to. |
| FIX1-08 | Wide steering signals (block select, byte write enables) are registered next to their loads. Replication is left to the tool through a `max_fanout` attribute. |
| FIX1-09 | Cycle counts are measured on the original harness with the original stall sequences and reported next to the original counts. Any difference is explained. |
| FIX1-10 | The gearbox is a separate module with a block-level output interface so that the integrator can exchange it for another gearbox without touching the activation store or the arithmetic. |
| FIX1-11 | Rejected revisions are kept under `rejected/` with the reason. |

## Microarchitecture choice

| Option | Gearbox data path | Cost | Decision |
| --- | --- | --- | --- |
| Original | 512-bit register, insert at `count_after × 8`, shift out by 272 | 512 FF, about six LUT levels with high fanout | fails 200 MHz |
| Register the shift amount only | still a 128 → 512 barrel insert | one extra stage, mux depth unchanged | not chosen: keeps the wide variable mux |
| 17-beat ring (17 × 128 bits), 8:1 block read mux | no input mux | 2,176 FF and a 272-bit 8:1 mux per engine | not chosen: four times the flip-flops |
| **Phase-steered ping-pong buffers** | two 34-byte buffers; each byte has four static sources | 544 FF, one LUT6 per bit, registered enables | chosen |

Reason the chosen option is exact: 17 beats are 272 bytes, which is eight
blocks. The position of every beat inside the block grid therefore repeats
with the beat index modulo 17, and it does not depend on stalls. The
activation section and the weight section each start on a beat boundary at
phase 0. Even blocks go to buffer A and odd blocks to buffer B. Eight blocks
per period is an even number, so the buffer of a block is also a function of
phase. A beat that completes a block may also start the next block, which is
in the other buffer. The following beat also writes only the other buffer,
because a block needs more than two beats. A completed buffer is therefore
stable for the cycle in which the next stage reads it.

## Pipeline

Edges are numbered from the edge that accepts a beat.

| Edge | Registers loaded |
| --- | --- |
| 0 | Stage: beat data, per-byte write enables for A and B, 2-bit source select per buffer, block-complete flag and buffer. Input counters and `s_ready`. |
| 1 | Buffers A and B. Block-valid, block buffer select, block index (read address), activation flag, last-block flag. |
| 2 | Block register: 32 weight bytes, decoded weight scale, activation bytes and scale read from the store. `blk_valid` only for weight blocks. |
| 3 | Activation blocks only: dedicated write register (data, address, enable). |
| 4 | Activation blocks only: distributed RAM write. |

The original loaded the block register at edge 1. Weight blocks are one
cycle later here. The activation store is written three cycles later, and the
earliest read of an index is more than 40 cycles after its write.

`s_ready` stays high from the launch until the last beat of the command. The
original dropped it between the activation and weight sections and could
accept one beat past the end of a command. Both differences are within
FIX1-04.

## Assumptions

- The result consumer accepts every `m_valid` cycle, as in the original.
- `start` is honoured only in idle. A new command does not begin before `done`.
- A stream that offers more beats than the command needs is a caller error.
  This engine does not accept the extra beats.

## Open questions

- Timing after the gearbox is not known. The previous report listed only the
  three worst paths, all in the gearbox. The scale multiply and negate, the
  128-bit alignment shift and the 64-bit accumulator may be next at 200 MHz.
- A hold violation on a distributed RAM data pin is normally removed by the
  router. FIX1-07 gives it a source with no other load. Only a routed run
  can confirm the result.
- `max_fanout` is honoured by Vivado synthesis. The local tools ignore it.

## Verification map

Run locally on December 7, 2026. No Vivado, no board.

| ID | Evidence | Result |
| --- | --- | --- |
| FIX1-01 | `cmp` of the two files against `orig/rtl`; original `parallel_tb.sv` binds the top with `.*` | pass |
| FIX1-02, FIX1-03 | `replay.py`: 10 single-engine fixtures (Icarus) and 12 parallel runs (Verilator, 1, 2 and 4 engines, with and without stalls). 45,064 rows equal the original RTL outputs and the oracle. Output hashes equal `parallel-results.json`. `make_engine.py` copies the arithmetic text. | pass |
| FIX1-04 | Beat counts equal the original in all 22 runs. `multi.py`: 40 commands back to back, source never idle, four modes. Original protocol properties: bounded 12 cycles and temporal induction. | pass |
| FIX1-05 to FIX1-08 | By construction in `rtl/ffn_gearbox34.v` and `rtl/projections.v`. Yosys maps the store to 20 distributed RAM cells per engine. | not timed |
| FIX1-09 | `summary.json`, table in `README.md` | reported |
| FIX1-10 | `ffn_gearbox34` port list | by construction |
| FIX1-11 | `rejected/README.md` | recorded |

## Results

- Cycle counts equal the original in 20 of 22 runs. The zero-row command takes
  46 clocks instead of 45. The stalled one-engine QKV run takes 86,966 instead
  of 86,968. The block register loads one clock later, and the ready gap
  between the activation and weight sections is gone.
- Four engines, Yosys UltraScale+ mapping: 140 DSP48E2 in both. LUT cells
  11,499 → 8,408. Flip-flops 9,641 → 11,741.
- The original RTL fails `multi.py`: it accepts one beat past the end of a
  command when the source keeps `s_valid` high. FIX1 does not.

## Remaining gaps

- No placed or routed timing. FIX1-05 to FIX1-08 are structural claims.
- The arithmetic stages are untouched and their slack at 200 MHz is unknown.
- One layer, one decode step, the original fixtures. No new model data.
- The multi-command and stall checks are simulation, not proof. The formal
  properties do not cover data values.
