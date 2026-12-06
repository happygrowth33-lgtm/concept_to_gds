# FFN-FIX1: projection engine timing repair

Revision 1, December 7, 2026. Simulated and logic-mapped locally. **No Vivado
run and no board run: timing is not verified.** Hashes of the tested RTL are in
`RTL_READY`.

## What changed

Top `projections_parallel` (`LANES=4`), its ports, the 128-bit stream format
with 34-byte blocks, and the Q24.40 arithmetic are unchanged. Only the front
of `projections.v` changed.

| Previous worst path | Change |
| --- | --- |
| Setup: `count` → 512-bit `bytes` register (7.533 ns, 84% routing) | New `ffn_gearbox34`. The beat's destination is a static function of the beat index modulo 17. Two 34-byte buffers, one 4:1 mux and one registered enable per byte. No fill count, no variable shift. `s_ready` is a flip-flop. Input beat is registered locally. |
| Hold: `bytes` → activation RAM data input | New `ffn_act_store` with a dedicated write register stage (data, address, enable) that has no other load. Read address is a flip-flop. Read data is registered with its weight block. |

Files in `rtl/`: `ffn_gearbox34.v` and `ffn_act_store.v` are new,
`projections.v` has a new front end, `kv_q8_block.v` and
`projections_parallel.v` are byte-identical to the originals in `orig/rtl/`.

## Results

Original testbenches, original fixture files, original stall seeds.

| Check | Result |
| --- | --- |
| 10 single-engine fixtures, Icarus | pass |
| 12 parallel runs (gate+up and Q/K/V, 1, 2 and 4 engines, with and without stalls), Verilator | pass |
| Rows compared with original RTL outputs and the oracle | 45,064, 0 mismatches |
| Accepted beats and bytes | equal to the original in all 22 runs |
| 40 commands back to back, source never idle, 4 modes | pass |
| Original protocol properties, bounded and induction | pass |

Layer 0 gate+up, 4,096 rows, 2,621,440 MACs:

| Engines | Accepted bytes | Clocks, no stall (original → FIX1) | Clocks, seeded stalls (original → FIX1) |
| ---: | ---: | ---: | ---: |
| 1 | 2,785,968 | 174,134 → 174,134 | 232,056 → 232,056 |
| 2 | 2,786,656 | 87,094 → 87,094 | 115,999 → 115,999 |
| 4 | 2,788,032 | 43,574 → 43,574 | 58,433 → 58,433 |

Two of the 22 runs differ in clocks: the zero-row command (45 → 46) and
stalled one-engine Q/K/V (86,968 → 86,966). All counts are in `summary.json`.

Yosys UltraScale+ mapping, four engines (estimate, not Vivado):

| RTL | DSP48E2 | LUT cells | Flip-flops | Distributed RAM cells |
| --- | ---: | ---: | ---: | ---: |
| Original | 140 | 11,499 | 9,641 | 72 |
| FIX1 | 140 | 8,408 | 11,741 | 80 |

## For the integrator

- **Combining with another gearbox.** `ffn_gearbox34` hands over
  `out_valid`, `out_block[271:0]`, `out_index`, `out_act`, `out_last`, with no
  backpressure and data valid for one cycle. A different gearbox with that
  interface drops in. The activation store staging in `projections.v` is
  independent of the gearbox and can be taken alone.
- **Behaviour difference.** `s_ready` now stays high between the activation
  and weight sections and closes after exactly the last beat. The original
  accepts one extra beat when the source keeps `s_valid` high after the last
  beat (`evidence/multi-original-rtl.log`). A shell that relied on that is
  not known.
- **Latency.** Weight blocks reach the block register one clock later than
  before. Command clocks are unchanged for the model workloads.
- **Not addressed.** The arithmetic after the block register is untouched.
  The previous report showed only gearbox paths, so the next limit at 200 MHz
  is unknown. `max_fanout` on the steering registers takes effect only in
  Vivado.

## Reproduce

```sh
python3 make_engine.py            # rebuild rtl/projections.v from orig/
/usr/bin/python3 replay.py        # needs numpy, iverilog, verilator
/usr/bin/python3 multi.py
yosys -Q -s evidence/protocol.ys
yosys -Q -s evidence/induction.ys
python3 map.py && python3 summarize.py
```

Evidence: `replay-results.json`, `summary.json`, `mapped.json`, `evidence/`.
Requirements and gaps: `spec.md`. Drafts replaced: `rejected/README.md`.
