# Resident Gemma decoder command contract

Use one programmable-logic command controller for Gemma 3 270M at the pinned
model SHA-256. The first release targets one position at a time and up to
256 positions. Host software owns tokenization, weight packing, DMA allocation
and loading one token descriptor. All numeric operators, stream transfers
and cache updates in the command schedule belong to programmable logic.

| ID | Contract |
| --- | --- |
| GDEC-1 | A new epoch begins only when the command path is quiescent. Independently validate that the seven aligned model, scratch, cache and rotary arenas are contained within low DDR and are pairwise disjoint. Initialize the hardware cache epoch before admitting the first token. |
| GDEC-2 | A token descriptor carries epoch, absolute position, token ID and a gather flag. Accept only the configured epoch, the next position, and a vocabulary ID in range. Warm-up positions may omit vocabulary gather after all 18 layers have updated their caches. |
| GDEC-3 | Issue one typed operator command at a time. A command supplies sequence identity, layer, head, dimensions, up to three source addresses and one destination, logical transfer counts and the causal span. The next command may consume a destination only after the prior endpoint returned quiescent success with matching identity and counters. |
| GDEC-4 | For each layer, project Q/K/V from the learned attention-normalized residual. Normalize and rotate Q/K and scale Q. Append the single K/V head in FP16, attend causally to at most the most recent 512 positions in local layers, and use every committed position through the current token in global layers 5, 11 and 17. |
| GDEC-5 | Project attention output, apply post-attention normalization and add the prior residual. Apply FFN normalization, quantize, execute gate/up, GELU-tanh and down, apply FFN post-normalization and add that residual. The two residual slots are disjoint. The fused FFN command retires only after every internal stage and output write drains. |
| GDEC-6 | After final learned RMS normalization and quantization, the tied GGUF vocabulary engine returns the least token ID among equal maximum scores. Gather that token ID through the checked command completion. |
| GDEC-7 | A mismatching same-sequence byte, command fault or numeric fault poisons the epoch. Reject later tokens until a new cache epoch is established. A stale unrelated completion cannot authorize a memory reuse. Keep the active command and result stable through backpressure. |

The executable command image is compiled from the independently pinned tensor
directory. Its LPDDR address layout identifies separate read-only body,
vector, tied head and fused FFN weight arenas. The fused arena is a load-time
rearrangement with no arithmetic, ordered by layer as gate, up, down within
each layer. Scratch includes disjoint residual, Q/K/V, intermediate,
quantized activation, signed Q40 and head-gather slots. The 256-position RoPE
coefficient arena packs local then global tables of 128 FP32 cosine/sine
pairs for each position. Tensor movement owns the layer-specific cache map.

The command wire counts describe committed scalar bytes at each endpoint.
Physical AXI counters can include bus rounding, stride padding, and burst
responses. The endpoint adapter records both. The PFL adapter uses signed
Q40 C/DMA results, and explicit commands convert from Q40 before forwarding
the logical FP32 tensor. Those commands retain the independent native
FP32 qualification boundary.

The resident command interface is independent of Linux process state. Read
the exact model shape and completion profile before translating it into the
PFL, vector, tensor-movement, GQA and KHH endpoint interfaces. Only an
integrated end-to-end replay and the paired KV260 campaign establish model
arithmetic, operation residency and hardware token/s.

## Executed schedule and connected endpoints

The 2048-context exact-body and exact-head profile contains 564 descriptors,
including cache BEGIN. Warm-up retires 560 operations and a gathered
position retires 563. The controller tests all local/global causal ranges
from positions 0–787 and validates the byte counts of 14,184 attention
commands in that range. The control test supplies a protocol responder.
It does not measure the numeric attention core.

The integrated memory-client top connects ops 1–5 and 7–12, mask
`0x00001fbe`. The same AXI transport serves the selected active actor.
Application-visible production acceptance still requires connecting PFL body,
FFN mode, and the vocabulary head. The compiled graph exports those typed
commands to an external endpoint interface and waits for matching quiescent
success before advancing.

Two real tied embedding rows with token IDs 2 and 9079 passed the entire
resident embedding, embedding-scale, learned RMS and Q8_0 quantization
prefix. Each case used 683 accepted reads, wrote 1,920 exact FP32 words and
a 688-byte packed activation row, and left the projection handoff pending.
The packed rows match the independent target-native A53 quantization capture.

```sh
BUILD=/absolute/path/to/new/decoder LONG_CONTEXT=1 \
  designs/gemma_decoder/check.sh /path/to/tensor-manifest.json /path/to/model.gguf \
  --context 2048 --exact-body --exact-head
```

## Fully linked RTL target

`gemma_decoder_kv260` connects GDE1 AXI-Lite, the local mover/vector/format/GQA
clients, the exact HP2 projection and FFN sector, and the native four-port
vocabulary head. The runtime-visible opcode bitmap is `0x00035ffe`. Native
execution uses op16 for standalone projections, op17 for FFN and op14 for
head plus greedy gather. The exact profile includes 546 descriptors
including cache BEGIN, with 542 commands per warm-up position and 545 per
gathered position. No host math backend exists in this top.

The four exposed AXI buses carry 128-bit beats. Port 2 serves the exact
projection/FFN endpoint. The head reads all four ports; port 0 serves its
final store and local operator traffic. Commands are serialized and the
ROM opcode stays stable until the selected endpoint retires after the last
response. The shared bus phase is therefore stable across all outstanding
traffic. A source manifest and lint pass are elaboration evidence. Independent
end-to-end replay, synthesis and board timing remain separate acceptance gates.

```sh
python3 designs/gemma_decoder/prepare_system.py \
  /path/to/tensor-manifest.json /absolute/path/to/new/rtl-release
verilator --lint-only --top-module gemma_decoder_kv260 -Wno-fatal \
  -f /absolute/path/to/new/rtl-release/sources.f
```

The source list uses Verilator-style `+incdir+` and `+define+` lines. Use
`deck.vh`, `deck.hex`, `gelu_groups.hex` and `gelu_shapes.hex` from the
same release. The package's source manifest pins their byte hashes.

The integrated control/fault test uses the fully linked RTL and its real
AXI transports. It verifies capability and profile registers, rejects aliased
arenas before any transfer, checks the GDE1 busy and publication bits while
a deliberately failed DDR read waits for its final response, rejects protected
writes, and opens a fresh epoch after the failure.

```sh
BUILD=/absolute/path/to/new/control-check \
  designs/gemma_decoder/check_system_control.sh /path/to/tensor-manifest.json
```

## Matched four-port projection candidate

This candidate uses the shared exact head/projection engine at `f23e64d`.
The ROM and UAPI retain the native profile. Op16 now uses four HP read ports
and returns the same ordered compact FP32 rows through HP0. The head phase and projection phase share an engine, so the dispatcher
cannot issue them concurrently. Op17 stayed on HP2 in that candidate and is
moved by the section below.

The standalone matched projection replay checked 39,168 exact FP32
outputs and reduced the 72-command subtotal from 2,222,676 to 590,760 RTL
clocks. This branch's full integrated result and physical timing require
separate qualification.

## Four-port in-place FFN

Op17 now runs on the shared head/projection engine under
[GFFN-1 to GFFN-6](../gemma_resident_head/spec.md). The descriptor keeps its
slot, activation source, destination and byte counts. `src1` becomes the
layer's gate matrix in the projection arena, with up directly after it, and
`src2` becomes the down matrix. Region seven is a 16-byte reserved slot in the
seven-base table. The HP2 endpoint keeps only the legacy Q40 projection.

```sh
python3 designs/gemma_decoder/prepare_system.py /path/to/tensor-manifest.json /absolute/new/release
python3 designs/gemma_decoder/tb/ffn4/ffn_source_gate.py /absolute/new/release /path/to/tensor-manifest.json
```

The source gate fails when the release still compiles the HP2 FFN engine,
dispatches op17 elsewhere, allocates a fused arena, or changes a frozen numeric
source. `tb/ffn4/ffn_system.sh` replays the frozen seven-position request
through `gemma_decoder_kv260` and fails unless every FFN command reads each of
its three matrices in equal quarters on HP0 to HP3.

## KV260 release package

`fpga/kv260` turns one commit into a relocatable Vivado 2022.2 input. The
commit must contain the four-port top (`d2d2de6`), its fault and restart
test (`a8a9bfa`), the fused RoPE product (`3f98cc6`), the four-port in-place
FFN (`361f3f6`) and their merge (`45165b3`).

* PKG-1. `freeze.py` reads RTL and packaging from Git objects of the named
  commit and refuses a working tree whose packaging differs from it. The
  vector engine must be byte-identical to the RoPE fix commit.
* PKG-2. The command ROM and the two compact GELU ROMs are pinned by SHA-256.
  The compact pair must expand to the board library's 65,536-entry binary16
  GELU table at all 37,378 addresses the bridge can reach. RoPE angles are a
  DDR arena written by the host; the PL holds no RoPE table.
* PKG-3. Sources are flattened to `rtl/NNN_name`, headers to `include/` and
  ROM images to `memory/`. Every include and ROM image resolves by bare name,
  module names are unique, no local path appears in any file, and
  `source-manifest.json` maps each compiled file back to its repository path.
* PKG-4. The block design holds only the PS, one MMCM, one reset block and
  five SmartConnects, and exports `csr`, `hp0`..`hp3`, the 125 MHz clock and
  its reset. `gemma_resident_top.v` joins the generated wrapper to the real
  `gemma_decoder_kv260`. The wrapper's 153 declarations are checked in Tcl
  before synthesis because the Vivado container has no Python.
* PKG-5. `decoder_resetn` is the active-low `proc_sys_reset` peripheral reset
  on the decoder clock, released after MMCM lock. The script checks its driver
  and polarity after validation.
* PKG-7. The package is the native in-place profile. `freeze.py` runs
  `tb/ffn4/ffn_source_gate.py` on the frozen sources and also requires the
  arena table `[106536960, 223744, 178257920, 90112, 108527616, 4194304, 16]`,
  18 op17 descriptors of 4,178,608 read bytes with gate, up and down inside
  the projection arena, no descriptor in region seven, ops 14, 16 and 17 on
  the shared head with four readers, four lanes, one body writer and one FFN
  pair store, and no `gemma_exact_ffn`. `source-manifest.json` records these
  with `bitstream_qualified: false`. Loading a built image needs the separate
  post-route release binding.
* PKG-6. The build sets `general.maxThreads` and `synth.maxThreads` to 1 and
  stops if Vivado does not read them back. It stops after synthesis on any
  `$readmemh` diagnostic, and requires positive setup and hold slack, complete
  routing and a clean DRC before writing the bitstream.

```sh
python3 designs/gemma_decoder/fpga/kv260/freeze.py /absolute/new/stage
python3 designs/gemma_decoder/fpga/kv260/smoke.py /absolute/new/stage /absolute/new/smoke
bash designs/gemma_decoder/fpga/kv260/run-lima.sh /absolute/new/stage /absolute/new/output
```

`smoke.py` needs Yosys, Verilator, Tcl and dtc. It checks the real top's 46
ports, the Tcl port check and three wrong wrappers, that each `.v` file parses
as plain Verilog, a Yosys elaboration of the real top from the staged files,
the lane slices, the reset wiring and the device-tree overlay. Its PS wrapper
is a port-only model written to the smoke output; the package has no stub.
`run-lima.sh` waits until the shared guest runs no other Vivado process,
samples guest memory during the build and collects kernel OOM records.

`resource.py STAGE NEW_OUTPUT --max-mib N` maps the decoder with Yosys in one
process under a sampled RSS ceiling. `resource.json` holds the raw totals and
`breakdown.json` the inclusive counts per module. Yosys counts are a pre-check
for area changes. Fit and timing come from Vivado reports.
