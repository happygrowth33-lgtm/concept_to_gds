# gemma_head_u_lane: results at RTL-simulation fidelity

December 8, 2026, Claude. Verilator 5.046 and Yosys only. No Vivado, no
board. Baseline `8f8311a`; baseline files are unmodified (hashes in
`baseline-sources.sha256`). Inputs in `inputs.sha256`: the 178,257,920-byte
head segment `f04e39f8…` and head inputs captured from real runs of the
pinned GGUF.

## Result

**The first-pass lane is bit-identical to the software bound on 589,824
real rows and takes 28.0 clocks a row at one beat per clock, against 48.0
for the plain lane on the same rows.** It is the unmodified
`gemma_q8_exact` behind a 18-byte unpacker and one XNOR per weight.

## Differential against the software oracle

The oracle (`tb/oracle.h`) is written from the definition, as intervals of
integer lane sums, not from the RTL's filled-nibble form.

| Case | Rows | Value mismatches | Largest-`U` row | Fault |
| --- | ---: | ---: | --- | --- |
| Real, short prompt position 0, all four quarters | 262,144 | 0 | equal | none |
| Real, storage positions 0, 7, 15, one quarter each | 196,608 | 0 | equal | none |
| Real with 30% input gaps and output stalls, 2 positions | 131,072 | 0 | equal | none |
| Random nibbles, activations, weight scales of both signs | 4,000 | 0 | equal | none |
| Activation scales of both signs | 2,000 | 0 | equal | none |
| Nibbles all −8, all 7, alternating; activations all −127 or 127 | 4 × 64 | 0 | equal | none |
| Zero activation: all bounds equal, `U = F = 0` | 64 | 0 | row 0 | none |
| Largest `U` at three rows | 40 | 0 | lowest index | none |
| Input gaps, output stalls, both | 3 × 2,000 | 0 | equal | none |
| Weight scale infinite; weight scale NaN; activation scale infinite; one row too many | 4 × 32 | not compared | not compared | set, as required |
| Read error on one accepted beat | 32 | 0 | equal | `transport_fault` set |

- On the real rows the oracle also confirms `U >= F` for every row
  (0 of 589,824 below), and the plain lane's `F` is bit-identical to the
  oracle's `F` on its 65,536 rows.
- Three mutations of the lane are each caught by the directed test: fill
  polarity inverted (11 cases fail), scale sign ignored (11), nibble order
  swapped (7). `mutations.txt`.

## First-pass clocks at line rate

One beat offered every clock, output always ready, 65,536 real rows (one
port's quarter), from the first weight beat to the last row:

| Lane | Bytes a row | Beats | Clocks | Clocks a row |
| --- | ---: | ---: | ---: | ---: |
| Plain `gemma_head_lane` | 680 | 2,785,280 | 3,145,776 | 48.0 |
| `gemma_head_u_lane` | 360 | 1,474,560 | 1,835,056 | 28.0 |

The first pass takes 58.3% of the plain lane's clocks (41.7% fewer), for
53% of its bytes. It is paced by the kernel, 20 clocks of feeding and 8 of
reduction a row, not by the 22.5 beats a row: the lane accepts a beat on
80% of clocks. The plain figure reproduces R19's 3,145,792 for op 14.
With 30% random gaps and stalls it is 36.6 clocks a row.

This is the first pass only. A complete two-pass command adds the
threshold row, the scan of the kept `U`, the survivor gather and the exact
second pass, none of which exists in RTL.

## Area, Yosys `synth_xilinx -family xcup`, flattened

| Module | LUT | FF | DSP48E2 | MUXF7 | MUXF8 | RAM64M8 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `gemma_head_lane` (baseline) | 8,240 | 2,155 | 42 | 2,054 | 760 | 39 |
| `gemma_head_u_lane` | 8,151 | 2,155 | 42 | 1,912 | 702 | 39 |

- As a replacement datapath the lane is 89 LUT smaller than the baseline
  lane. As an additional lane next to the exact one it costs the whole
  8,151 LUT and 42 DSP a port.
- The cheaper integration is one kernel per port with the expansion and
  the record length selected by a mode bit. That merged lane was not built
  or mapped; its delta is not measured.
- Generic mapping, not Vivado. No timing figure.

## Not covered

- Two-pass op 14, the `U` store or DDR spill, the embedding lookup from two
  planes, the four-port merge, and late read errors of other bursts
  (`spec.md`, Integration obligations).
- Formal properties: none. Protocol and equivalence are tested by
  simulation only.
- The unpacker keeps the baseline's shift structure; its logic depth was
  not measured.

## Reproduce

Tools: `tools.txt` (Verilator 5.046, Yosys), GCC 15 for the capture tool.
`$B` is the repository's `build` directory; `$R` any scratch directory
outside git. Inputs are private and not in this commit; their SHA-256 are
in `inputs.sha256` (paths relative to `$B`).

| Input | SHA-256 (first 16) | What |
| --- | --- | --- |
| `kv260-gemma-dma-evolve/full-runtime-data/segments/head.bin` | `f04e39f80b7a3c7a` | 262,144 head rows of 680 B, from the pinned GGUF |
| `kv260-gemma-board/build/local/model.gguf` | `e00cf79514204dfe` | pinned model, used only to capture head inputs |
| `hidden-short.bin`, `hidden-storage.bin` | `ab5cb0bfe59ac4f0`, `b5603c2f90ff9f1c` | 16 positions × 640 float32 each, produced below |

```
cd designs/gemma_head_u_lane
tb/build.sh $R                      # Verilator models: $R/obj_u/tb_u, $R/obj_plain/tb_plain
$R/obj_u/tb_u directed              # evidence/directed.json

# head inputs (needs the local runtime: llama.cpp 5f7e166c built with GCC as in
# $B/kv260-max-campaign/full-npu/exact-board, and expf_board.c of full-npu/holdout-q40)
src=$B/kv260-gemma-board/build/local/src; lib=$B/kv260-max-campaign/full-npu/exact-board/gcc-build
gcc-15 -O2 -ffp-contract=off -c $B/kv260-max-campaign/full-npu/holdout-q40/expf_board.c -o $R/expf_board.o
g++-15 -O2 -std=c++17 -ffp-contract=off -I$src/include -I$src/ggml/include tb/capture_hidden.cpp $R/expf_board.o \
    $lib/src/libllama.a $lib/ggml/src/libggml.a $lib/ggml/src/libggml-cpu.a $lib/ggml/src/libggml-base.a -fopenmp -o $R/capture_hidden
$R/capture_hidden $B/kv260-gemma-board/build/local/model.gguf 16 "<short prompt>" $R/hidden-short.bin
$R/capture_hidden $B/kv260-gemma-board/build/local/model.gguf 16 "<storage prompt>" $R/hidden-storage.bin
# prompts: keys short and storage of $B/kv260-gemma-board/systems/ssd_npu/gemma_board/prompts.json

H=$B/kv260-gemma-dma-evolve/full-runtime-data/segments/head.bin
for q in 0 65536 131072 196608; do $R/obj_u/tb_u real $H $R/hidden-short.bin 0 $q 65536; done
$R/obj_plain/tb_plain real $H $R/hidden-short.bin 0 0 65536
$R/obj_u/tb_u real $H $R/hidden-storage.bin 0 0 65536
$R/obj_u/tb_u real $H $R/hidden-storage.bin 7 65536 65536
$R/obj_u/tb_u real $H $R/hidden-storage.bin 15 196608 65536
$R/obj_u/tb_u real $H $R/hidden-short.bin 9 131072 65536 0.3
$R/obj_u/tb_u real $H $R/hidden-storage.bin 3 0 65536 0.3      # evidence/real.jsonl, in this order
tb/area.sh $R                       # evidence/stat-*.txt, area.json
```

Arguments of `real`: head file, hidden file, position, first row, rows,
optional probability of an input gap and of an output stall per clock.
Each program exits non-zero on any mismatch. Mutations: the three `sed`
substitutions named in `mutations.txt`, applied to a copy of the lane.
