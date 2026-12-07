# PFL1 board interface

The Linux 5.15 platform driver binds the PFL1 register aperture at 0xa0100000 in the combined FPGA image. One process can own the coherent userspace mapping at a time. The default 64 MiB allocation fits 18 persistent 4,096-row weight slots. The platform requests a 31-bit DMA mask, tries a 32-bit allocator mask when required by the kernel, and verifies the complete allocation's physical scatterlist against its DMA addresses and the 31-bit endpoint before publishing the device.

Build on the target using its matching kernel headers with `make`. This yields `pfl1.ko`, `libpfl1_user.so` and `pfl1_quiescent`. The combined deployment helper owns the privileged load and restore sequence. Run the exclusive quiescence helper with both PFL1 and the separate head driver idle before unbinding either module. An open VMA, other active owner, missing clock or DMA without a terminal indication requires the board owner to stop the restore. A timeout leaves the allocation and clock pinned.

## Call the accelerator

Open one `struct pfl1_context` with `pfl1_open`. For one execution, place B activation records (680 native Q8 bytes plus 8 padding bytes each) followed by R 680-byte weight rows at an aligned byte offset of `ctx.buffer`. Pad only the end of the weight stream to 16-byte alignment. With persistent weight slots, reserve 8 × 688 bytes in front of each weight matrix and position a smaller activation batch immediately before those weights. The supported ranges are 1–4,096 rows and 1–8 tokens.

Set `struct pfl1_run` to zero, then fill offset, rows, batch and the requested compact result slice. Set `result_ptr` to an owned signed 64-bit output array and `result_capacity` to its element count. Calling `pfl1_run(&ctx,&run)` reads only the specified row and token ranges. Each returned row stores adjacent requested tokens, while the kernel reads the hardware with its fixed eight-token BRAM stride. Zero both selection ranges, first indices, pointer and capacity to collect counters with zero result reads.

A successful ioctl requires exact hardware byte/beat, row and result counts, terminal success, positive cycles, and clear arithmetic flags. One output consumes two actual AXI-Lite register reads and represents a signed Q40 value. Keep data and results private to the serialized request until it returns. An error invalidates the result. Check `errno` for a bad descriptor, hardware count or transfer error, arithmetic range failure, outstanding work or timeout.

## Timers and checks

- `command_ns` starts immediately before START and ends on the poll that observes terminal status or timeout.
- `readback_ns` covers terminal counter collection and selected result PIO. `result_words` counts 32-bit output reads; `result_bytes` counts their payload bytes.
- `kernel_ns` starts on ioctl entry, includes lock admission, descriptor handling, command and copying results, and ends before copying the final small status structure.
- `user_ioctl_ns` is measured by the C wrapper around the ioctl call and excludes application-side activation staging.

Run `cc -O2 -Wall -Wextra -Werror test_pfl1.c -o test_pfl1 && ./test_pfl1` on Linux to exercise the actual command code against synthetic CSRs. The separate qualification/real and qualification/directed board fixtures supply independent numeric answers for physical acceptance.
