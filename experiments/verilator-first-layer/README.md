# Speed of the fixed N4 first-layer simulator

**Keep the frozen N4 generated model at host `-O1` for this workload.** Compiling its hot unit at `-O2` increased median first-layer CPU time by 33.0% and wall time by 24.6%. All six runs returned the same 32 native output blocks, 53,664 written bytes and 221,459 simulated clocks. The complete AXI receipt includes 23,442 AR, 2,694 B and 6,000,640 read bytes.

| Three alternating runs per arm | Original O1 | Candidate O2 |
|---|---:|---:|
| Wall times, seconds | 7.85, 5.55, 7.16 | 9.35, 8.92, 8.64 |
| Median wall time | 7.16 s | 8.92 s |
| Median CPU time (user + system) | 5.45 s | 7.25 s |
| Median host instructions | 55.72 billion | 49.23 billion |
| Median host cycles | 12.89 billion | 17.46 billion |
| Generated hot object size | 348,096 bytes | 1,042,840 bytes |

The hot object grew 3.00×. The instruction count fell 11.7% while host cycles rose 35.5%. Cache-miss events were not collected, so these counters establish the effect but cannot attribute it to instruction-cache behavior. The single recompile cost 16.11 s wall, 12.21 s CPU and 192,233,472 bytes maximum RSS. There is no positive compile-cost break-even at the observed rates. Guest paging samples stayed zero through the build and runs. Wall time includes concurrent host activity. All paired CPU times favored O1. The experiment covers position zero through the first layer; the output-head scan and complete token were outside the timing window. The O2 full-request binary was linked for inspection and received no full-request qualification. [Six runs and build hashes](result.json).

## Where the scalar simulator spent its time

One read-only macOS sample of the live official heldout simulator collected 85 main-thread stacks over one second at 10 ms spacing. 83 stacks reached the same clock-edge `eval_step()` call. The Verilator nonblocking-assignment dispatcher appeared in 80 stacks, including 44 that reached HardFloat recoded multipliers and 3 that reached recoded adders. No stack landed in a top-level logging or trace-write routine during that second. The scalar harness evaluates once with the clock low and once on the rising edge. Its counters and AXI observers run per cycle, while FFN payload dumps and flushes occur at command completion. The build has waveform tracing disabled. This one sample measures a narrow interval of an active command. [Sanitized profile and binary pins](sample.json).

The scalar generated hot compilation command contains `-Os` followed by **`-O2`**. The corresponding N4 command ends in **`-O1`**. In both cases clang uses the last host optimization level. Verilator's separate `-O2` setting applies to its RTL optimization pipeline. The first-layer shim uses its own build flags. This experiment changes only that N4 generated hot translation unit to host `-O2`, preserving its existing PCH, generated sources, helper and slow objects, shim object, eval calls, AXI evidence and native ROMs.

## Reproduction

Use the frozen macOS ARM64 Verilator 5.046 `build/r2` directory from AGY's N4 first-layer release together with the private authorized fixture and stage memory. Python 3.11+, Darwin `/usr/bin/time -l`, the matching Apple C++ compiler/PCH and its original Verilator headers must be available. Choose a fresh absolute output directory. The launcher compiles exactly one existing unity translation unit at low priority and links the original PC32 harness. It additionally links the unmodified full-request harness for reuse. The six timed runs each execute the original invalid-BEGIN test and the complete 32-output first layer.

```sh
python3 experiments/verilator-first-layer/replay.py "$N4_R2" "$NEW_BUILD"
```

The release records the compiler options and immutable archive, generated sources, harness, transaction receipts and native reference hashes. The verifier reconstructs all output addresses, validates every 16-byte strobe and compares every output digest to the archived A53/vector-arithmetic oracle. Mutating the first write's address, strobe or data fails the verifier. It also requires byte-identical full, AXI, logical, FFN and write traces and the exact public endpoint. The original AGY oracle is in the local source-only verification checkout at commit `074a03831f7619760e3d118553ef061c3e990709`, file `designs/gemma_decoder/n4h1_full_request/layer.py`.
