# KV260 attention prototype

The Zynq processing system writes query and KV words from Linux. The programmable
logic stores the words in the existing local SRAM, runs the attention kernel,
and returns the weight denominator, four signed weighted sums, tag and epoch.
The [subsystem contract](../../spec.md) defines the register map and arithmetic.

| ID | Requirement and acceptance evidence |
| --- | --- |
| FPGA-1 | Use the KV260 K26 device and a 100 MHz PL0 clock for both AXI GPIOs, the bridge, SRAM and kernel. Require nonnegative routed setup and hold slack, clean routing, no critical DRC violations and successful Vivado bitstream generation. |
| FPGA-2 | A request consists of address, read/write flag, write data, and a toggle. Latch data and error before or with acknowledgment. Accept each toggle once and retain the response until the next acknowledgment or reset. The host presents stable data before changing the command, waits for acknowledgment, and allows one outstanding operation. |
| FPGA-3 | Synchronous reset aborts a pending transfer, clears its result and error, captures the current toggle without issuing a command, and resets the subsystem. PL reset or the host reset bit may initiate reset. |
| FPGA-4 | Replay the same deterministic bus script in RTL and on the programmed KV260. Match exact data and error bits for directed cases, fixed-seed vectors, and captured Gemma 3 270M activations. Include 1–4 loaded pages, all-masked input, signed extremes, invalid accesses, partial load, retained results, acknowledgment and reset/reload. |
| FPGA-5 | Record source hashes, Vivado reports, payload hashes, and physical replay results. Verify the FPGA manager reports operating and restore the previously active starter image after the run. |

| Address | Host output | Host input |
| --- | --- | --- |
| `0xa0000000` AXI GPIO | 11 bits. Address [7:0], write [8], toggle [9], reset [10]. Defaults to reset asserted. | 32-bit bus response data. |
| `0xa0010000` AXI GPIO | 32-bit bus write data. | Acknowledgment [0] and error [1]. |

Gemma replay uses four quantized lanes of one attention head and up to 16 KV
entries per fixture. Expected results use the integer contract's clamped
power-of-two weights. For synthesis, the target is a single-clock FPGA
implementation inferred from the existing SRAM RTL. Board measurements cover
the Linux-to-PL transaction path. Kernel cycle budgets are checked in RTL.

### Q8_0 projection block extension

| ID | Requirement |
| --- | --- |
| DOT-1 | A completed block accepts 32 signed bytes X and 32 signed bytes Y. Return four signed 32-bit sums, assigning each product X[i] × Y[i] to lane (i % 8) / 2 with integer division. The four sums retain the ordering of llama.cpp's Armv8-A NEON fallback for the Cortex-A53. The CPU applies each GGUF block's scale. |
| DOT-2 | Read 0x24 for unit ID 0x51384431 (Q8D1). Write zero to 0x24 to start a block or discard the previous one. In order, send eight pairs of words: write X to 0x28, then Y to 0x2c. Each word contains four consecutive bytes with the earliest in bits 7:0. The eighth Y acknowledgment publishes the four results at 0x30, 0x34, 0x38, 0x3c and increments the read-only 32-bit block counter at 0x44 modulo 2^32. |
| DOT-3 | Premature result reads, out-of-order writes, wrong access direction and nonzero start commands return an error and zero data without side effects. Results remain readable until start/reset. Reset clears partial and completed state and the block counter. All other addresses retain their original behavior. |
| DOT-4 | Check independent per-lane scalar calculations on signed extrema, unit impulses across each index, fixed-seed random blocks, reset/abandon and malformed transactions. The programmed accelerator must close routing and timing at 100 MHz. |

Run `bash check_replay.sh /absolute/new-run-dir gemma-activations.json` to
replay both the captured attention fixtures and the independent Q8 oracle.
From this directory, `yosys -s q8_prove.ys` additionally checks the GPIO
response protocol to a bound of ten rising edges, starting in reset. It
assumes a single outstanding Q8 address and stable inputs until acknowledgment.
The properties cover reset response, read-data/error retention, bounded
acknowledgment latency, signature and zero data for writes/errors. This
bounded run does not reach an entire 32-element block; arithmetic is checked
by the directed and randomized block simulations.

After the KV260 Vivado build, convert its `kv260-npu.bit` using ZynqMP
bootgen with `-process_bitstream bin` and a BIF entry
`[destination_device = pl] kv260-npu.bit`. Use
`bash package_q8.sh kv260-npu.bit.bin new-package-directory` to generate the
device tree and firmware manifest for the separate `kv260-gemma-dot` app.

On a Linux Vivado 2022.2 host with the KV260 board files and K26 support,
`bash build_q8.sh /path/to/board-repo /absolute/new-run-directory` stages
the RTL, runs implementation, checks routed DRC, converts the bitstream and
verifies the firmware manifest. Each invocation uses a fresh directory.
