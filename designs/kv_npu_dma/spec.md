# KV attention with a read DMA

The DMA accepts one descriptor, reads a contiguous KV snapshot from a source
memory port, and writes it to the existing [NPU bus and page store](../kv_npu_sram/spec.md).
It starts attention and returns the result with the original command identity.
Source memory can be supplied by a testbench or an SSD controller adapter.

| ID | Contract |
| --- | --- |
| KDMA-1 | One rising-edge clock and an active-high synchronous reset. A descriptor contains a word-aligned 32-bit byte base, 1–4 pages, a packed four-lane INT4 query, an 8-bit tag and a 4-bit epoch. Accept one descriptor through ready/valid and hold its result through completion ready/valid. Reject invalid page counts, misalignment and address overflow without accessing source memory. |
| KDMA-2 | Each page contains seven 32-bit words in the NPU SRAM format. Issue single-outstanding source reads for `base + 4*i` in ascending order. Hold the request through stalls. Only successful source responses may write the local store. Finish loading every requested word before starting attention. |
| KDMA-3 | Return the exact integer denominator and four signed 28-bit sums defined by the attention contract. Return the descriptor tag and epoch. A rejected descriptor or source error returns one error completion with zero payload. An internal NPU bus error or unexpected result identity clears the NPU before reporting an error. |
| KDMA-4 | Reset aborts the descriptor and drops its completion. Reset masks command-ready, completion-valid and source memory handshakes. The source adapter must also discard pre-reset responses. On success or error, accept the next descriptor only after the completion is consumed. |
| KDMA-5 | Target 100 MHz in Nangate45. A four-page descriptor must produce its first valid completion within 480 cycles in the benchmark with the idle source ready on two of every three cycles, a two-cycle source response delay, and a ready completion sink. Measure from descriptor acceptance to the first valid completion and count the accepted source words. |

The source port has a read address and request ready/valid, plus read data,
error and response ready/valid. The source returns one response for each
accepted request, holds its response until accepted, and flushes on reset.
The snapshot is immutable while the DMA reads it. Source memory arbitration,
AXI/NVMe adaptation, PHY, and storage-media timing sit outside this port.

A DMA that fills the existing single-port store keeps the known arithmetic and
bus contract. A DMA-to-kernel stream with two page buffers could overlap fetch
and compute, but adds buffering, ownership, and throttling logic. Start with
fill-then-compute and measure transfer and compute separately before comparing
an overlapped design.

The synthetic vectors cover lengths, bad descriptors, source faults, reset
and completion backpressure. A model-derived replay supplies selected query,
key, and value lanes from a real Gemma 3 270M checkpoint. The four-lane
quantized slice checks transport and the existing integer operator. Gemma's
full head, learned attention behavior and token generation remain in software.

## Reproduce the checks

From the repository root after `make setup`, choose a fresh absolute build
directory and run the synthetic, formal, physical, and mapped-netlist checks.

```sh
output="$PWD/build/kv-npu-dma-run"
sources="$PWD/designs/kv_attention/rtl/kv_attention.v"
sources="$sources $PWD/designs/kv_npu_sram/rtl/kv_page_sram.v"
sources="$sources $PWD/designs/kv_npu_sram/rtl/kv_npu_sram.v"
sources="$sources $PWD/designs/kv_npu_dma/rtl/kv_npu_dma.v"
make DESIGN=kv_npu_dma PLATFORM=nangate45 RTL_FILES="$sources" BUILD="$output" NUM_CORES=4 check
make DESIGN=kv_npu_dma PLATFORM=nangate45 BUILD="$output" netlist-sim
```

The formal run assumes reset on its first sampled clock. It proves reset
masking and recovery, independent request/response phases, interface exclusion
during completion, and stable stalled source addresses and completion payloads.
The numeric and latency tests are simulation replays under the stated source
memory schedule.

For the Gemma replay on Apple Silicon, create a workspace-local model environment
and fetch the pinned [MLX checkpoint](https://huggingface.co/mlx-community/gemma-3-270m-4bit/tree/6d7c2cd12b03111095d38c8fb81a72b0596fe5e2).

```sh
uv venv --python 3.12 build/gemma-dma-env
uv pip install --python build/gemma-dma-env/bin/python \
  'mlx==0.32.5' 'mlx-lm==0.26.3' 'numpy==2.5.5' 'transformers==4.57.3'
checkpoint="$(build/gemma-dma-env/bin/python -c 'from huggingface_hub import snapshot_download; print(snapshot_download("mlx-community/gemma-3-270m-4bit", revision="6d7c2cd12b03111095d38c8fb81a72b0596fe5e2", allow_patterns=["*.json", "*.model", "*.safetensors"]))')"
build/gemma-dma-env/bin/python designs/kv_npu_dma/capture_gemma.py \
  "$checkpoint" "$output/gemma-activations.json"
.tools/venv/bin/python designs/kv_npu_dma/model.py --gemma-trace \
  "$output/gemma-activations.json" > "$output/gemma-vectors.txt"
vvp "$output/verify/kv_npu_dma/sim.vvp" "+vectors=$output/gemma-vectors.txt" > "$output/gemma-rtl.log"
vvp "$output/verify/kv_npu_dma/netlist.vvp" "+vectors=$output/gemma-vectors.txt" > "$output/gemma-netlist.log"
cmp "$output/gemma-rtl.log" "$output/gemma-netlist.log"
```

The capture runs three prompts through the full software model with greedy
decode and a KV cache. It records four token steps per prompt at layers 0, 5,
and 17, using head 0. For the RTL replay it selects lanes 0–3 from the
256-lane query, keys and values, takes up to 16 causal cache entries, and
quantizes query/key to signed INT4 and value to signed INT8. The frozen
integer reference calculates the expected results independently of the DMA
and RTL. The trace records software-generated token IDs, the checkpoint weight
hash, versions, quantization scales, and replay inputs.

## Measured results

The fill-then-compute baseline passed RTL and mapped-netlist replay for the
synthetic suite and all 36 model-derived descriptors. The synthetic four-page
benchmark took 269 cycles against the 480-cycle budget. A bit flip in a source
value word was detected by the integer result check.

| Pages | Gemma slices | DMA source bytes per descriptor | Cycles to completion |
| --- | ---: | ---: | ---: |
| 1 | 3 | 28 | 99–101 |
| 2 | 9 | 56 | 152–161 |
| 3 | 9 | 84 | 218–227 |
| 4 | 15 | 112 | 278–290 |

The 100 MHz Nangate45 build reported +7.731 ns setup slack, +0.094 ns hold
slack, 20,232.5 µm² instance area, 10,015 standard cells excluding fillers,
3.127 mW estimated power, and zero detailed-router violations. The build
uses standard-cell storage. The source response timing is a simulation
assumption. Full-head Gemma arithmetic, an SSD controller and PHY, and
manufacturing signoff require separate implementation and evidence.
