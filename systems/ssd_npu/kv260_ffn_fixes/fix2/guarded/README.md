# Fix 2 rev2 — stop acceptance at the final weight beat

The continuous-valid source exposed a descriptor boundary fault in the original projection and Fix 2 rev1. In the failing test, the zero-row command consumed 43 activation beats. Its one-row successor should have stopped at a cumulative 129 beats, but the old receiver accepted beat 130 while emitting its final block. That beat belonged to the next command. A source that deasserts valid exactly at the command length hid the defect in the earlier numerical regression.

The guarded tile disables input ready while the last completed block of the last weight row is pending emission. Its last input beat has already transferred. The existing state moves to DRAIN on the next edge, so the guard covers precisely the exposed cycle. The 43-beat activation limit also covers zero-row commands. No new counters, per-row padding or state registers were added.

| Four-engine case | Fix 2 rev1 | Guarded rev2 |
| --- | ---: | ---: |
| Over-offer, four source/gap combinations | Four failures at cumulative beat 130 | Four passes, 8,531 exact beats and 160 correct results each |
| One layer, 4,096 gate/up rows, ideal source | 43,574 cycles | 43,574 cycles |
| Same layer, independently stalled sources | 58,433 cycles | 58,433 cycles |
| Input / output on that group | 2,788,032 / 32,768 bytes | 2,788,032 / 32,768 bytes |
| Matched XCUP mapping, LUT1–LUT6 / FF / DSP48E2 | 9,606 / 9,201 / 140 | 9,690 / 9,201 / 140 |

All twelve 1/2/4-engine gate/up and QKV jobs produced the same 33,792 oracle values, row order, elapsed cycles, per-port commit cycles and byte counts across revisions. The independent edge fixture exercised 40 consecutive descriptors per mode with 64 additional offered beats after the last descriptor. There were zero result mismatches and zero extra handshakes in all four modes. The 84 extra mapped LUTs are a pre-placement estimate. Rev2 uses 1,809 fewer LUTs than the original 11,499-LUT matched baseline. The standalone guarded tile has no routed frequency or physical throughput measurement; its predecessor retains its own physical evidence.

## Replay

From this directory, provide the local original projection bundle, the frozen independent integration fixture, and the hash-pinned Gemma GGUF. The integration verifier uses Python 3.10 or newer. The model replay also requires NumPy and Verilator. Scripts preserve prior boundary traces and write new runs under verify/.

```sh
python3 boundary.py --integration /absolute/path/to/ffn-fixes/integration
python3 ../compare.py --original /absolute/path/to/projections --model /absolute/path/to/model.gguf --candidate rtl --output verify/replay
python3 map_guard.py
yosys -Q -s guard-always-valid.ys
yosys -Q -s guard-local.ys
python3 audit_guard.py
```

Tile SHA-256 is `6fe434d26464e53c6a4d5373fcf0a3ab54718d037f1fc3b41e5c4a6e4ccce6cb`. The original packed gearbox remains at SHA-256 `9b8e547bba0b1ee036c0e00ef80b24fa5eb74276be5082dea8e2814727c578d7`. The dot pipeline and parallel wrapper are byte-identical to rev1.

Yosys proved the final-handshake invariant by temporal induction under arbitrary valid and reset inputs. Once the last block's final beat transfers, ready is low during block emission and the transition to DRAIN. An independent beat budget checked 0–3 rows with continuously asserted valid to depth 184, including command completion. An additional 184-cycle search with completely arbitrary source gaps was stopped without a verdict; arbitrary-gap command budgets for every row count have no formal closure claim. The continuous-stream simulation and seeded-stall simulations cover longer descriptor sequences.
