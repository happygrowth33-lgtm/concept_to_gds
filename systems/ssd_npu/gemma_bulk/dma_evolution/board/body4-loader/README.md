# KV260 BODY4 with independent prefill

This directory prepares an offline board-owner handoff for the `kv260-head4-body4-prefill` image. The live benchmark runner owns the board. Qualification requires one KHH2 head, four B1 projection workers and a separate B1–B8 projection endpoint on HP2. The registered hardware baseline for this overlay is revision `446f3d3`.

## Build and identity

Build `prj4_quiescent.c` and `prj4_smoke.c` with `cc -O2 -Wall -Wextra -Werror -I<prj4-header-directory>` on the target. The header is `full-runtime/experiments/kv260-full-runtime/body4/driver/prj4.h` under the campaign directory. Keep the executable hashes alongside the running kernel, module vermagic, head and body UAPI source hashes, firmware and fixture manifest.

| Device | Linux module | Address | Allocation |
| --- | --- | --- | --- |
| /dev/kv260-hp-bench | khh2 | 0xa0020000 | buffer_mib=176 |
| /dev/kv260-projection4 | prj4 | 0xa0100000, 0xa0180000, 0xa0200000, 0xa0280000 | Six driver-owned coherent allocations of fixed sizes |
| /dev/kv260-prefill | pfl1 | 0xa0300000 | Fifth-specific module, prg_image=1, buffer_mib=64 |

All three devices share the PL0 reference clock at `zynqmp_clk` index 71. The quiescence helpers report the reference clock. Physical clock rates for the head and projection cores come from the routed design and its clock configuration.

## Deployment contract

The board owner separately approves the SHA-256 of the wrapper installed under `/root`. Its nine arguments are independently approved SHA-256 values in this order.

1. Candidate bitstream
2. Candidate DTBO
3. Candidate shell.json
4. KHH2 module
5. Head quiescence helper
6. Aggregate PRJ4 module
7. PRJ4 quiescence helper
8. Fifth-specific PFL1 module
9. Fifth-specific PFL1 quiescence helper

The shell checks a single operating starter overlay, claims the shared hardware lock, makes root-private copies of the nine inputs and verifies their bytes. It requires `fdtget` and checks candidate device-tree register windows, compatible strings, worker order, PL0 clock fixups and all eight AFI width fields before switching. An existing candidate firmware directory must contain exactly the three approved files and match them byte-for-byte. On the live image the AFI node must bind to the `afi-fpga` driver and report every expected RDCTRL and WRCTRL configuration field. These are evidence of requested configuration and successful binding. The small per-port read/write tests provide the behavioral checks. Direct register readback is outside this interface.

After binding, quiescence helpers open their respective devices read-only, with a five-second user-space timeout and one-second kill grace. The wrapper checks their clocks, zero pending markers, absence of BUSY and zero module references. The aggregate helper reads all four statuses with one PRJ4_QUIET ioctl, including workers that had no rows. Linux tasks stuck inside an uninterruptible kernel operation may outlast a user-space deadline. The image must remain in place on uncertain hardware state.

Each fixture and the final runner execute as ubuntu. Preserve the hashes of every user executable, fixture and runtime library with the experiment evidence. The private rollback log records removal and restoration. Transient ACLs are revoked and checked before all three exclusive quiescence and refcount checks. The wrapper unloads fifth, aggregate, then head and verifies the exact operating starter image after restoration. Missing bindings, open handles or unretired commands retain the candidate for the board owner.

## Physical qualification checklist

- Verify the release manifest, routed build, correct A0300000 fifth driver and immutable workload inputs. Stage the unprivileged model entry at `dma-evolve-v1/user_body4.sh`. It receives the candidate bitstream hash as its only argument.
- Run the inherited KHH2 small fixture for data differentiation across all four head ports.
- Run `prj4_smoke` on eight rows using the 20-block Q8_0 shape. It first requires `EINVAL` for a two-token aggregate request. The valid request assigns two rows to each worker. Each worker must complete 43 activation beats, 85 weight beats, 16 output bytes and one write response. Check all eight signed Q40 words after one exact-sized read by the submitting thread. Independently known row results, before scaling by 2^40, are −80, 20, −60, 40, −40, 60, −20 and 80.
- Verify the Gen1 fifth-path fixture manifest and run its transport checker, including B8. Run `body4/fifth/fixtures/qualify.py` for variable-width fifth projection checks against `body4/runtime/libprg_user.so`.
- Check all three devices idle once more before calling the full-model runner. Preserve raw tokens, per-port counters, transfer bytes and real elapsed time in that runner.
- On a driver-reported fault or timeout, save the failing exit and rollback evidence. Public driver commands cannot inject AXI read/write faults or arbitrary addresses. Use the driver hardware double and RTL fault tests for those cases. A drained terminal error permits safe cleanup while the measured workload still fails.

## Reproducible offline checks

Run `python3 test_loader.py` on a machine with dtc/fdtget for the exact overlay, six malformed overlays and simulated rollback state transitions. Run `sh test_helpers.sh <prj4-header-directory>` on Linux with a GNU-compatible linker to check both helper binaries against a syscall double, including a pending-only worker, a busy worker, an omitted write response and a wrong output row. These tests use synthetic hardware states. Physical execution requires the board owner's deployment and recorded results.
