# Host compiler setting for the pending run03 simulators

The scalar and Tier1 diagnostics use the exact generated RTL models and clocks from the frozen run03 scalar and Tier1 archives. Each compiler pair changes the host optimization level of one generated translation unit. The other archived members, runtime objects and injected observation shim remain byte-identical within the pair.

**Using host `-O1` for the one generated hot object saved 30.9% of process CPU on scalar and 36.4% on Tier1.** The full LM sweep and native first-layer outputs, clock counts and AXI transactions matched across compiler options for each architecture.

| Metric for one body + full head, O2 → O1 | Scalar | Tier1 |
|---|---:|---:|
| Process CPU, seconds | 115.27 → 79.70 | 105.22 → 66.97 |
| Body CPU, seconds | 7.48 → 4.82 | 8.61 → 6.07 |
| Full head CPU, seconds | 107.75 → 74.85 | 96.56 → 60.87 |
| In-harness monotonic elapsed, seconds | 131.08 → 92.08 | 127.03 → 106.99 |
| Complete endpoint, system clocks | 3,367,204 on both | 2,166,056 on both |
| Full head issue-to-retire, system clocks | 3,145,849 on both | 1,966,188 on both |
| Hot object size, bytes | 1,006,224 → 315,768 | 1,013,552 → 322,064 |
| One-time compile CPU, seconds | 4.05 | 4.11 |

Each LM command accepted **178,258,608 read bytes, 696,323 AR, four written bytes and one B**. Both arms produced DDR token 2 and every native score bit agreed. The scalar accepted-channel SHA-256 is `6181f7c899c7aa06282cefcffa87469ef94442620d11c207421e2d0cbf0c4922`; the Tier1 hash is `3bb2df8f7d38c33520c64bb49720bed556c768ca92b151f4f66a5cd04d575cbc`. Run03 uses 125 MHz system clocks, a 125 MHz scalar or 200 MHz Tier1 head clock, and the archived 192/96 ns, 12.229 GB/s shared read/write responder. [Scalar measurements](scalar-result.json) and [Tier1 measurements](tier1-result.json).

There was one successful complete run per compiler per architecture (four complete invocations). The scalar and Tier1 recompiles together used 8.16 CPU seconds. A single matched diagnostic saved 35.57 and 38.25 CPU seconds, respectively. These one-pair results establish a measured saving on this host and query. Timing uncertainty over multiple independent runs and the CPU cost of full prompts remain unmeasured. Tier1 O1 was suspended while the physical guest paged, then resumed. Its 106.99 s monotonic interval includes that hold; Darwin `time -l` reported 81.57 s for the same run. Monotonic timing and process CPU are reported separately above. The already-reserved scalar and Tier1 short2, short16 and storage16 invocations retain their original binary pins. No full request has been counted under the alternative binaries.

## Explicit opt-in package

The private package is named `run03-host-o1-v1`. It contains `run03-scalar-host-o1`, `run03-tier1-host-o1`, `release.json` and `SHA256SUMS`. The canonical full harness and complete runtime ROM stay attached to each named executable. Toolchain was Apple clang 17.0.0 (clang-1700.0.13.5) and Verilator 5.046 on macOS ARM64. The release records the actual normalized host compile command, generated headers and sources, unchanged runtime and full harness object pins, original and candidate archives and executables. The active change was the last `-O2` on the host compile replaced with `-O1`; other compile/code generation settings, including Verilator `-O2`, were preserved. Any subsequent full request using this package must record its own executable hash and qualification. [Opt-in release manifest](release.json).

## What runs

1. The physical top receives the normal register-programmed BEGIN and first TOKEN. It executes the original short-fixture first-layer descriptors through PC32, including op16 projections, op17 FFN, attention, RMS, quantization and residuals. The 32 complete physical output blocks must match the prior native oracle’s addresses, byte strobes and 53,664 data bytes.
2. A private copy of the runtime-loaded ROM replaces only the PC33 descriptor with the original PC545 op14 descriptor. Both refer to the real 262,144-row LM geometry on these models. PC29 leaves the 688-byte Q8 FFN activation at the exact scratch address used by op14 (`0x20003000`). This is a real first-layer query. The official final-layer activation and generated token belong to a different workload. The original simulator ROM stays frozen.
3. Independent C++ weights-by-row arithmetic uses the original signed integer products, separate binary32 operations and parity/four-lane reduction order. All 262,144 score words and IDs must agree with the four live lane transfers before selection. The output word must equal the argmax with lowest-ID tie priority. All scores were finite. The native winner was **row 2, FP32 bits `0x4206bf45`**, and the SHA-256 of the little-endian native score array was `23040af4832b9d1c0d0dfd4052b083292f19997bc7ad1fc978217809bb3279fd`. The activation SHA-256 was `d98ceb744f459dd3bfa9eec0a387741d907631ea0eba981b8f5d7a2bc8a55210`.
4. Per accepted transaction, a streaming SHA-256 records port, HP edge, channel and the complete AR/AW fields, R words/response/last, W words/strobes/last, and B response. The two compiler arms must also match per-command AXI stalls/outstanding/latency, logical accesses, FFN payloads, all write addresses/strobes/values and the complete console trace after exclusion of host timestamps. The test stops after the full LM command retires and writes its DDR result. It does not retire a complete canonical request or claim a hardware throughput gain.

The scalar generated model exposes a class member named `score_bits` which the generated winning-score logic does not read. Using that member as a monitor failed at the first transferred row (expected nonzero, observed zero). The released probe explicitly requires the mapped signal feeding each generated lane's best-score update. Both members, all source pointers and the actual runtime guard are part of this test's scope.

## Inputs and reproduction

Use the macOS ARM64 matching compiler/Verilator build, immutable run03 arm directories and its authorized native input files. `N4_R2` supplies the pinned sparse DDR model and the independent PC0–32 native receipt. `ORACLE_DIRECTORY` contains the native `oracle.h` checked against its frozen public hash. `HEAD_WEIGHTS` points to the original 178,257,920-byte tied LM head. Generate requests and run variants sequentially into a fresh absolute build. No board or physical tool is needed.

```sh
P=experiments/verilator-first-layer/run03/pair.py
python3 "$P" prepare "$RUN03" "$N4_R2" "$ORACLE_DIRECTORY" "$HEAD_WEIGHTS" "$NEW_BUILD"
python3 "$P" scalar "$RUN03" "$N4_R2" "$ORACLE_DIRECTORY" "$HEAD_WEIGHTS" "$NEW_BUILD"
python3 "$P" tier1 "$RUN03" "$N4_R2" "$ORACLE_DIRECTORY" "$HEAD_WEIGHTS" "$NEW_BUILD"
python3 experiments/verilator-first-layer/run03/release.py "$RUN03" "$NEW_BUILD" "$NEW_RELEASE"
(cd "$NEW_RELEASE" && shasum -a 256 -c SHA256SUMS)
```

Each arm writes the accepted diagnostic receipts to its own directory. Its `full-diagnostic-o1` executable separately links the alternative hot object with the **original full-request harness**. Its SHA is recorded for audit. These executables were linked for separate future qualification. Existing queue jobs continue to refer to their original immutable binaries and complete model qualification remains a separate run.

The timed shim uses the proven sparse backing for shared DDR and the same byte/strobe/missing-data checks in both compiler arms. It adds per-transfer hashing and score comparison for both, and the body timestamp includes startup. End-to-end process CPU equals user plus system CPU as measured by Darwin time. The full request may have a different ratio of compute, memory traffic and host observation cost. Raw tensors, logits, binaries and model-generated C++ are excluded from this release.
