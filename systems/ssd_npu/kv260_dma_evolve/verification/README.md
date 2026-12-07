# Independent KV260 PFL1 Gen1 result-writeback acceptance

The comparator uses signed little-endian Q40 outputs in contiguous
row-major order. Its byte address is `dst + 8*(row*B + token)`.
Gen1 keeps the same GGML projections, 125 MHz PFL1 computation and
200 MHz KHH1 head. START 1 uses the existing MMIO aperture. START 3
writes complete PFL1 results to coherent DDR over HP2.

## RTL evidence

Icarus verified the Gen1 candidate built from RTL at `9a3fb24`.
Five small fixtures derived from independently checked prior **physical**
Gemma outputs covered batches 1, 3, 4, 6 and 8 under two seeds.
There were 480 exact DMA comparisons and 240 exact MMIO comparisons.
The B3 and B1 cases use odd output lengths and check the bytes after
the enabled low half of the last 128-bit write. Coherent-DDR ownership
depends on the separately verified host driver.

The complete 4,096-row, 8-position storage tile wrote 262,144 bytes
across 1,025 accepted bursts and reproduced all 32,768 Q40 outputs.
The differing 4 KiB alignment of the testbench output base creates
one extra burst. This test took 286,689 simulated fabric cycles under
the captured artificial stalls. It measures the RTL and endpoint
model.

The slave drives read and write backpressure independently, including
a mode where AWREADY waits for WVALID. The acceptance bench also
holds the final B response while polling BUSY, injects failure on
both the first and final responses, checks the write-traffic gap after
a failed input read, and verifies invalid bounds and overlapping
descriptors. It reads the exact original MMIO values and verifies
that comparison mode emits no DDR writes. Mutations confirmed that
the gate rejects reordered packed words, discarded SLVERR and DONE
before final B.

The compact checks use 120 mathematically distinct signed results
from raw short, storage and held-out physical traces. Frozen trace
SHA256s, original row numbers and separate input and output digests
are recorded in the fixture manifests. The max-size fixture also
exercises the boundary between gate and up weights, final projection
row and largest exact result count. Binary weights, vectors and raw
trace bytes stay local.

## Reproduction

Run from the concept-to-GDS checkout with Python 3.11 or later,
Icarus Verilog and the original locally archived Gemma GGUF.

```sh
campaign=build/kv260-gemma-dma-evolve
review=$campaign/review
archive=build/kv260-gemma-live-ffn
oracles=build/kv260-gemma-evolution/systems/ssd_npu
old_model=$archive/board/physical-combo/model
gguf=build/kv260-gemma-board/build/local/model.gguf
rtl=$campaign/hw/designs/kv260_live_prefill/rtl

python3 "$review/freeze.py" "$old_model" "$gguf" "$review/vectors-rerun" --full
python3 "$review/run_rtl.py" "$rtl" "$review/vectors-rerun" "$review/rerun" \
  --case short_b6 --case storage_b8 --case storage_tail_b4 \
  --case holdout_tail_b3_odd --case short_b1_odd
python3 "$review/run_rtl.py" "$rtl" "$review/vectors-rerun" "$review/rerun-full" \
  --case storage_full_b8 --seed 51269 --timeout 160
python3 "$review/mutations.py" "$rtl" "$review/vectors-rerun" "$review/rerun-mutants"
```

## Existing three-worker physical controls

The original 213⅓ MHz KHH1 versus CPU replay used three pinned workers
and verified 15 exact requests and 136 kernel head decisions. The
output rate increased from 6.9777 to 9.2847 tokens/s, a 33.14% median
paired gain. This cohort measures the output-head change.

The later Gen0 combined-image control kept the 200 MHz head fixed,
with native gate/up versus PFL1 MMIO gate/up, both on three pinned
workers. All 17 output requests were exact with 289 head certificates.
There were 217,088 independently rechecked raw Q40 values across
the qualification captures. Native delivered 9.1145 tokens/s and PFL1
MMIO 8.9537. The median paired change was −2.06%.

```sh
python3 "$review/baseline.py" "$archive/board/three213" \
  "$oracles/gemma_board/evidence/ollama.json" "$oracles/gemma_evolution/holdout.json" "$archive/review"
python3 "$review/board_gate.py" "$campaign/board/baseline" "$campaign/board/combo_trial.py" \
  "$oracles/gemma_board/evidence/ollama.json" "$oracles/gemma_evolution/holdout.json" "$archive/review" "$gguf" \
  --firmware-sha 3d36ca6e0d4d78013b3a5eee3b2548a3786541210d7ef5604be30dbc434454b6 --legacy
```

The Gen1 release requires matching board firmware, exact signed
writeback results and correct word/byte counts for all three arms
on the same image. The performance gate uses six source-pinned
search rounds and compares against the highest-rate accepted control.
The resulting measurement includes computation, AXI transfer,
scheduling and CPU copy. It remains a separate run from both
controls above.

The Gen1 checker binds the acquisition script and CPU sampling source
to their recorded hashes, requires one physical transcript with
idle restore, checks all 42 cases in the exact frozen sequence, and
independently recomputes the three complete Gemma Q40 traces. It also
checks three signed transport fixtures in both physical return modes.
The board gate's transport receipt contract passed four existing
software-shim model outputs, while five changes to returned bytes,
B responses, mode-specific PIO, tail position and bus error were
rejected. This only exercises the checker.

The Gen1 kernel owns a separate coherent low-DDR destination and
does not map it into userspace. Hardware increments the accepted
byte/response counters. After terminal success and a read barrier,
the driver copies the validated row/token window to the caller.
The 32-bit aperture count applies only to the legacy result reads.
The kernel copy is included in total ioctl time. The Gen1 module
belongs with the Gen1 bitstream; Gen0 responds to the new capability
CSR offset with SLVERR.

```sh
python3 "$review/board_gate_test.py" "$campaign/sw/host-qa"
python3 "$review/board_gate.py" "$campaign/board/physical-gen1" "$campaign/board/gen1_trial.py" \
  "$oracles/gemma_board/evidence/ollama.json" "$oracles/gemma_evolution/holdout.json" "$archive/review" "$gguf" \
  --firmware-sha "$bitstream_sha" --deployment-log "$root_wrapper_log"
```
