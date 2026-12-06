# Gemma 3 270M dense projection matrix

Four independent RTL input ports finished layer 0's 4,096 gate/up outputs in 43,574 clocks and its 1,536 Q/K/V outputs in 16,374 clocks. One port needed 174,134 and 65,334 clocks on the same decoded input. Each simulated port could independently deliver 16 bytes every clock and had an always-ready result sink. Shared DDR, AXI, CPU launches, weight packing and output write-back are outside this measurement.

| Operator | Engines | Input bytes | Output bytes | Ideal-source clocks | Seeded-stall clocks | Ideal speedup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Gate/up | 1 | 2,785,968 | 32,768 | 174,134 | 232,056 | 1.000× |
| Gate/up | 2 | 2,786,656 | 32,768 | 87,094 | 115,999 | 1.999× |
| Gate/up | 4 | 2,788,032 | 32,768 | 43,574 | 58,433 | 3.996× |
| Query/key/value | 1 | 1,045,168 | 12,288 | 65,334 | 86,968 | 1.000× |
| Query/key/value | 2 | 1,045,856 | 12,288 | 32,694 | 43,399 | 1.998× |
| Query/key/value | 4 | 1,047,232 | 12,288 | 16,374 | 21,955 | 3.990× |

The common clock and launch drive one, two or four physical instances of the dense operator. Every port processes a balanced contiguous output-row shard, receives a separate copy of the 688-byte padded activation and commits tagged signed 64-bit results. Four ports emitted four simultaneous results in each ideal-source case. Each gate/up call reads 2,785,280 weight bytes, and each QKV call reads 1,044,480 weight bytes. Under the controlled stalls, each independently seeded source inserts gaps on approximately 25% of cycles where it could present the next beat. Four-port issue could consume 64 bytes per clock, or 6.4 GB/s at an assumed 100 MHz. A real system must share bandwidth with other traffic and write its outputs.

Grouping alone saved 54 clocks and 688 input bytes for gate/up, and 108 clocks and 1,376 bytes for QKV relative to serial launches on the same engine. The first result arrived at cycle 96 with an ideal source. Measured clocks run from launch through final completion and exclude inter-command software idle time.

## Mapped logic estimate

| Engines | DSP48E2 | LUT1–LUT6 cells | FF | RAMB18 / RAMB36 / URAM |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 35 | 2,851 | 2,411 | 0 / 0 / 0 |
| 2 | 70 | 5,873 | 4,821 | 0 / 0 / 0 |
| 4 | 140 | 11,499 | 9,641 | 0 / 0 / 0 |

Yosys mapped and checked each actual parallel RTL configuration with the UltraScale+ primitive library, flattening the engine hierarchy and omitting I/O and clock buffers. Primitive LUT counts exclude RAM, shift-register and multiplexer primitives listed separately in mapped.json. Placement, routing, achieved frequency, power, DDR shell area and shell timing belong to separate physical implementation evidence.

## Numerical replay

The source model is the pinned Gemma 3 270M Q8_0 GGUF with SHA-256 `e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881`. The host llama.cpp revision is `5f7e166cbf7b9ca928c7fad990098ef32358ac75`, configured with armv8-a NEON, no FMA contraction, and no Metal, Accelerate or BLAS. The callback captured inputs and outputs directly at each layer-0 multiplication. The first single-token decode follows the prompt “The capital of France is” and consumes token 9079. Input vectors matched bit-for-bit within each shared group. GGUF type, shape, offset, per-matrix hash, input hash, and CPU output hash are in results.json.

| Projection | Rows × inputs | Maximum absolute error vs CPU float32 | Float32 bit matches |
| --- | ---: | ---: | ---: |
| Gate | 2,048 × 640 | 5.61824e-7 | 592 / 2,048 |
| Up | 2,048 × 640 | 3.73439e-7 | 575 / 2,048 |
| Query | 1,024 × 640 | 1.59638e-5 | 265 / 1,024 |
| Key | 256 × 640 | 4.46622e-6 | 76 / 256 |
| Value | 256 × 640 | 3.07325e-6 | 66 / 256 |

All 5,632 distinct outputs met the predeclared CPU tolerance of `1e-5 + 1e-5 × abs(cpu)`. The RTL result matched the independent quantized arithmetic oracle exactly for all 11,264 single-tile full-model-weight row checks and all 33,792 parallel-matrix row checks. Fixed-point and CPU arithmetic differ in their floating-point reduction/rounding. Bitwise CPU agreement occurred for 1,574 of 5,632 final float32 values. These runs cover one layer and one decode activation per group. CPU propagation through GELU, multiplication, the FFN down projection, Q/K normalization, RoPE, attention, later layers and sampling remains an integration experiment.

Each independent oracle block takes an exact integer dot over signed int8 vectors, multiplies it by both stored finite binary16 scales and 2^40, floors it, and sums it into the row result. Binary64 can represent these single-block terms exactly because the integer dot and the two scale significands require at most 42 bits together. Sources inject zero rows, zero activation, seven odd-padded weight rows, negative and subnormal scales and source stalls. Counters, global row tags, flags and completion were checked by the RTL testbenches. Yosys temporal induction with length two proves single-tile reset, launch, beat and row counting, busy encoding and completion pulse assertions. Arithmetic and multi-lane aggregation are simulation-checked.

## Replay

Python needs NumPy. The single-tile replay uses Icarus and the concurrent replay uses Verilator with a C++ toolchain. The archived capture.bin contains float32 input and output callback records and can be reused.

```sh
python3 run.py --model /absolute/path/to/model.gguf
python3 parallel.py
yosys -s protocol.ys
yosys -s induction.ys
python3 map.py
```

To regenerate the CPU capture on Apple arm64, build the pinned llama.cpp as static libraries with the described options and pass the model, source directory and build directory to the capture script.

```sh
MODEL_PATH=/absolute/path/to/model.gguf LLAMA_SRC=/absolute/path/to/llama.cpp LLAMA_LIB_BUILD=/absolute/path/to/build bash capture.sh
```

The generated vectors directory holds raw model weight fixtures and per-port RTL output rows. Replay regenerates those files from the local model. The Vivado integration boundary is `projections_parallel` with parameter `LANES`, single input `clk` and synchronous active-low `resetn`. Capture an output on every `m_valid` with its row index. A system integration must provide sufficient output buffering or add backpressure.
