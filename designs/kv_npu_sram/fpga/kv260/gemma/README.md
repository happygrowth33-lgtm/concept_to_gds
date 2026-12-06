# Gemma 3 270M on the KV260

This FPGA experiment moves row 0 of the first attention query projection into the K26 programmable logic during single-token decoding. Every row consumes 640 input activations and weights in 20 Q8_0 blocks. Four signed partial sums per block return to the Cortex-A53. The processor applies the checkpoint scales, completes the other projection rows, runs the other model layers and emits a token. Multi-token prefill stays on the processor. Model weights are loaded through Linux from a GGUF file. PCIe, NVMe, NAND and an SSD controller are outside this measurement boundary.

## Build

Clone `https://github.com/happygrowth33-lgtm/concept_to_gds` and check out the experiment revision that supplied the Q8D1 bridge and Gemma client. The reference weights are `ggml-org/gemma-3-270m-GGUF` at revision `360e988e4c99209d62d171ca1a46aceb4b224791`. The Q8_0 GGUF SHA-256 is `e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881`.

Use two clean llama.cpp source trees at `5f7e166cbf7b9ca928c7fad990098ef32358ac75`. On AArch64 Ubuntu Jammy, build the reference using `systems/ssd_npu/gemma_board/build.sh`. Apply `gemma/patch_llama.sh /path/to/second/llama.cpp` in the second tree and use the same build script. Both use ARMv8-A NEON. The loader rejects a missing unit, wrong firmware signature, missing work or mismatched completion count.

For the physical build use Linux Vivado 2022.2, the KV260 board definition and K26 part `xck26-sfvc784-2LV-c`. Run `designs/kv_npu_sram/fpga/kv260/build_q8.sh /path/to/board-repo /absolute/new-build` with Vivado, Bootgen and dtc on PATH. This stages the sources, runs `build.tcl` and writes the firmware package and SHA256SUMS under `new-build/package`. The design requires a routed 100 MHz PL clock. The byte ordering, protocol, hardware counter and directed checks are specified in [the board contract](../spec.md). Package the image with ZynqMP Bootgen and the matching device-tree overlay. Use firmware package name `kv260-gemma-dot` consistently for the image, overlay firmware property, DTBO and installation directory.

## Run and decide

Stage the pinned model, prompt fixture, reference runner (install the paired-mode version as `run-paired.py`) and client in `/home/ubuntu/gemma-kv260` using the Gemma board benchmark. Place the candidate CPU shared library with the same client and remaining reference libraries under `q8dot/`. The reference benchmark must have generated `baseline-01/reference.json`. Place `board_campaign.sh` beside the model. Place the firmware package, its `SHA256SUMS` and `run_board_test.sh` in `q8dot-firmware/`. From Ubuntu on the KV260, run the command below with the selected CPU baseline thread count.

```sh
base=/home/ubuntu/gemma-kv260
threads=4
sudo bash "$base/q8dot-firmware/run_board_test.sh" --gemma-dot "$base/board_campaign.sh" "$threads"
```

The privileged loader checks the existing overlay, verifies package hashes, obtains the board lock, programs the image, grants access to the two GPIO devices, runs the client as the invoking user and restores the previous image on exit. Each of two prompts generates 16 tokens, repeated three times. Before timing, the qualification process compares each computed row bit-for-bit against the pinned native Q8_0 kernel. In the six PL-enabled timed runs, the selected row uses the programmable-logic result. Each trial has a matched control using the same rebuilt library with the PL path disabled. Arm order alternates by round. Each process reports 16 rows including one warm-up row, 320 hardware blocks and 10,240 signed integer products. Model load and warm-up precede the timed window.

Retain the package hashes, Vivado timing, route and DRC summaries, loader log, qualification stderr, timed stderr files, reference JSON and timed JSONL. A functional pass requires all six token-ID sequences and delivered bytes to match the CPU reference plus the expected hardware counters. For each of three rounds divide 32 delivered tokens by the summed elapsed time for the two prompts. Compare the median of these three rates with the strongest CPU setting under the same model, workload and thread count. The tokens/s numerator counts delivered tokens and the denominator includes prefill, sampling and decode. GPIO supplies operands from userspace for this first port, incurring 21 acknowledged transfers per 32 products.

An ASIC candidate can reuse the arithmetic contract and RTL. It needs a separate synthesis library, SRAM mapping, clock constraints, placement, routing, extracted timing and physical verification for its target process. The FPGA image is the deliverable for the KV260 campaign.
