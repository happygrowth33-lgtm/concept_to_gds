# KV260 Dual 128-bit HP AXI4 Burst Transport (`kv260_hp_reader`)

## Purpose

High-bandwidth PL DDR4 read transport for the KV260 Gemma 3 270M campaign,
implementing the `kv_hp_reader` streaming burst engine and `kv_hp_dual_reader`
`'KHB1'` (`0x4b484231`) dual-port shell specified in
`build/kv260-max-campaign/INTERFACE.md`.

## Requirements

| ID | Requirement |
| --- | --- |
| `KHP-1` | Single rising-edge PL clock (`target 200 MHz`) and active-low synchronous `resetn`. `kv_hp_reader` exposes exact lowercase `INTERFACE.md` ports (`clk, resetn, start, base_addr[31:0], length_bytes[31:0], busy, done, fault, stream_valid, stream_data[127:0], stream_ready, m_axi_*`). |
| `KHP-2` | Validate `base_addr[3:0] == 0`, `length_bytes != 0`, `length_bytes[3:0] == 0`, and `{1'b0, base_addr} + {1'b0, length_bytes} <= 33'h0_8000_0000` (`DDR_LOW`, no 32-bit wrap). Reject invalid commands without asserting `m_axi_arvalid` and terminate with `done = 1, fault = 1`. |
| `KHP-3` | Issue pipelined 128-bit (`ARSIZE = 3'd4`) `INCR` (`ARBURST = 2'b01`) bursts up to `MAX_BURST_BEATS = 16` and `MAX_OUTSTANDING = 8` in flight. Automatically split bursts at every `4 KiB` address boundary (`araddr[31:12] == last_beat_addr[31:12]`). Hold `AR` signals stable while `ARVALID && !ARREADY`. |
| `KHP-4` | Reserve internal FIFO capacity (`FIFO_DEPTH = 128` beats = `2 KiB` per port) at `AR` issue so line-rate `R` bursts never overflow. Retain `stream_data` and `stream_valid` losslessly across arbitrary `stream_ready` backpressure in exact DDR byte order. |
| `KHP-5` | Detect non-`OKAY` `RRESP`, early `RLAST`, or missing `RLAST` at burst end; stop new `AR`s, honor `ARVALID` stability on any already-presented `AR`, drain all in-flight `R` bursts through `RLAST`, and pulse `done = 1, fault = 1`. Signal `done` on normal runs only after the final 16-byte beat is consumed on `stream_valid && stream_ready`. |
| `KHP-6` | `kv_hp_dual_reader` wraps two `kv_hp_reader` units (`HP0`, `HP1`) behind the `'KHB1'` AXI4-Lite CSR map (`0x00..0x38`), supporting single-port (`mode[0]=0`) and concurrent dual-port (`mode[0]=1`) operation, internal line-rate checksum sink (`mode[1]=0`) vs. external compute stream handoff (`mode[1]=1`) with independent backpressure, elapsed `cycles` (`0x1c`), delivered `bytes0/1` (`0x20/0x24`), `beats0/1` (`0x34/0x38`), and 32-bit little-endian word XOR `checksum0/1` (`0x28/0x2c`). |

## Verification Matrix

| Requirement | Evidence |
| --- | --- |
| `KHP-1..5` protocol invariants | Bounded formal proof (`formal/prove.ys`, `formal/properties.sv`) checking `AR` stability, `4 KiB` non-crossing, `DDR_LOW` bounds, `stream_valid/data` backpressure stability, and FIFO non-overflow. |
| `KHP-2..6` functional, stall & fault | SystemVerilog independent-scoreboard testbench (`tb/kv_hp_transport_tb.sv`) + Python `178,257,920 B` chunked DMA checksum/counter oracle (`model.py`): directed 4 KiB splits, misaligned/wrap/DDR_HIGH faults, `RRESP`/early-`RLAST`/late-`RLAST` drain, seeded independent `AR`/`R`/`stream_ready` stalls on HP0 vs HP1, single- vs dual-port modes, and synchronous reset recovery. |
| Synthesizability & lint | `verilator --lint-only -Wall` + `yosys` standalone Xilinx UltraScale+ synthesis (`synth_xilinx -family xcup`) on both `kv_hp_reader` and `kv_hp_dual_reader`. |
