# Four-port Gemma 3 270M output projection

| ID | Contract |
|---|---|
| KHH2-1 | One synchronous active-low reset and four independent 128-bit read-only AXI4 HP ports. Preserve the KHH1 32-bit AXI4-Lite command/status 0x00, ID 0x04, MODE 0x08, CYCLES 0x1c, FEATURES 0x30 and rows/port 0x38. KHH2 identifies as 0x4b484832, features=9. |
| KHH2-2 | For physical port p=0..3 set 32-bit base and byte length at 0x40+8p and 0x44+8p. Legacy 0x0c/0x10/0x14/0x18 alias ports 0,1. Return accepted stream bytes and XOR of 32-bit little-endian words at 0x60+8p and 0x64+8p. Legacy 0x20/0x24 and 0x28/0x2c report bytes and XOR for lanes 0,1. |
| KHH2-3 | Mode 4 enables four head tiles together. R is even 2..65536. Each disjoint 16-byte aligned low-DDR DMA buffer holds one 688-byte activation prefix (20 Q8_0 34-byte blocks then eight pad bytes) and R successive 680-byte rows with the original half scale and signed quantized weights. Each len=688+680R, end <=0x80000000. Global row IDs are p×R+local_index. The full tied head R=65,536 consumes 44,565,168 B per port, 178,260,672 B per command. Mode 0 uses port 0 for bandwidth; mode 1 uses 0 and 1. Other modes are rejected. |
| KHH2-4 | One shared cycle counter measures all four concurrent lanes. Wait for all active reader terminals and tile completions; measure wall-clock cycles from accepted start to terminal on the common clock. Preserve per-port bytes, data XOR, row count, accepted beat count and sum of Q40 row scores. Fault on AXI error or mismatched coverage and drain outstanding reads before reporting terminal. Invalid or overlapping descriptors issue no reads. |
| KHH2-5 | Successful mode-4 result window for p=0..3 starts at 0x100+0x80p. +0 flags bits1:0 and valid slots bits11:8, +4 rows, +8 beats, +0x0c/+0x10 low/high score checksum. Rank k at +0x20+12k is global row ID, lo, hi of signed Q40 score. Equal scores preserve ascending IDs. Host combines up to 16 candidates, certifies a strict greedy winner or calls the original complete CPU head. Arithmetic flags force CPU fallback. Preserve reference and raw counts in physical trials. |

This mapping duplicates the 688-byte activation on each port and gives each port a contiguous range to prefetch. Compare against the verified two-port 213 MHz image with identical software output and clock-accounting boundaries. End-to-end token/s and PCIe/NAND performance require separate physical measurements.

## Verification and implementation

The executable oracle derives signed Q40 scores from the pinned Gemma GGUF and raw Q8 activation bytes captured on the board. Its row IDs in the sampled test refer to the compact test spans. A production R=65,536 command maps those IDs directly onto the full vocabulary. Simulation checks independent AXI stalls, blocked result reads during execution and after transport faults, tied and negative scores, invalid descriptors, arithmetic output and bytes consumed. The shell uses the existing Vivado top name `kv260_hp_bench` so the physical build can apply the four-port PS design to the same AXI-Lite address.

Run the offline flow from the Git root. To include all 32 recorded Gemma activations, set `KHH2_MODEL` to the pinned Q8_0 GGUF and `KHH2_CAPTURE_DIR` to the directory containing `q8-cases.json` and `measured.json`. Use absolute paths.

```sh
make DESIGN=kv260_hp_head4 PLATFORM=kv260 BUILD="$PWD/build/khh2-check" check
```

The optional captured replay exercises 1,024 sampled GGUF rows. The always-on directed checks cover KHH2-1 through KHH2-5. An 18-cycle bounded SAT check exercises AXI-Lite response stability and active descriptor immutability. The complete directed simulation exercises the reachable command and result sequence beyond that bound. Yosys maps the shell to UltraScale+ primitives and checks netlist connectivity. FPGA frequency, wall-clock DDR bandwidth, resource utilization after routing and whole-model token/s belong to the separate Vivado and physical KV260 runs.
