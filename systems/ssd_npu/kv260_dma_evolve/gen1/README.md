# Gen1 physical three-arm cohort: row-result DMA does not pass the rate gate

Archived December 8, 2026 from `build/kv260-gemma-dma-evolve/board/gen1`, which
the coordinator downloaded after the run of 22:05:09 to 22:09:55 UTC on
December 7. Archiving used no board access, Vivado or RTL. The scorecard was
fixed beforehand in the [physical contract](../physical-contract.md), which is
byte-identical to the board-side `gen1-contract.md`.

## Verdict

All 42 receipts are present, in schedule, and exact against the frozen oracle.
The frozen product gate needs a median paired gain of at least 3% with all six
pairs positive over the fastest accepted control. Native is the fastest
control. DMA misses the gate against both controls.

| Arm, layer-0 gate/up | Median delivered tok/s, 6 rounds | Median post-first-token tok/s | Rounds, delivered tok/s |
| --- | ---: | ---: | --- |
| Native CPU | 9.1409 | 13.5160 | 9.171, 9.131, 9.177, 9.102, 9.118, 9.150 |
| PFL1, MMIO result read | 8.9979 | 13.4947 | 8.998, 9.003, 9.036, 8.853, 8.997, 8.966 |
| PFL1, DMA result write | 9.0865 | 13.4644 | 9.203, 9.139, 9.063, 6.575, 8.994, 9.110 |

| DMA against | Median paired change | Positive pairs | Gate |
| --- | ---: | ---: | --- |
| Native | −0.843% | 2 of 6 | fail |
| MMIO | +0.906% | 4 of 6 | fail |

Delivered tok/s is `32 / (short elapsed + storage elapsed)` per round, prompt to
final token. Post-first-token rate is reported separately and is the same
within 0.4% across arms, as expected for a prefill-only change.

## This cohort is diagnostic, not quiet

- `unattended-upgrades` ran on the board throughout. [`host-before.txt`](host-before.txt)
  shows two of its processes at 33.7% and 28.5% CPU on CPUs 1 and 2, and
  [`host-after.txt`](host-after.txt) shows `dpkg-query` and `needrestart` as well.
- Only round 3 meets the quiet rule of the contract. 14 of the 42 pre-group
  windows exceed it. No measurement was removed.
- Round 4 short DMA took 2.740 s against a 1.351 s median, with 1.00 busy core
  equivalents in the window before it. That single request produces the
  −27.8% and −25.7% round-4 pairs. The medians above do not depend on it, and
  the gate fails with or without that round.
- Native repeatability inside the cohort: 9.102 to 9.177 tok/s, sample CV 0.33%.
  The DMA-versus-MMIO change of +0.9% is small against the host activity, so
  it is not reported as a gain. The contract allows one further complete
  cohort as a quiet cross-check.

## What the transport change did

Median per request, first-token path, from `PFL_LAUNCH` and `PFL_RETURN` counters:

| Prompt, arm | Driver result readback | Kernel copy to user | Device command | Submit envelope | FPGA cycles | 32-bit result reads | DMA bytes written |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| short, MMIO | 11.855 ms | 0.288 ms | 1.406 ms | 16.414 ms | 174,435 | 49,152 | 0 |
| short, DMA | 0.003 ms | 1.608 ms | 1.776 ms | 6.127 ms | 220,517 | 0 | 196,608 |
| storage, MMIO | 55.199 ms | 0.523 ms | 5.618 ms | 64.383 ms | 697,892 | 229,376 | 0 |
| storage, DMA | 0.011 ms | 7.147 ms | 7.349 ms | 17.467 ms | 912,962 | 0 | 917,504 |

DMA removes the result reads and cuts the submit envelope by 10.3 ms and
46.9 ms. It adds a kernel copy and more device cycles. The offload as a whole
still costs more than the three native workers spend on layer-0 gate/up, which
is why DMA stays below native.

## Correctness receipts

- 42 of 42 requests: prompt IDs, 16 output IDs and delivered bytes equal the
  frozen oracle hashes. 672 certified head decisions, 0 fallbacks, 0 errors.
- Three DMA qualification requests compared 217,088 device outputs against the
  native shadow. Analyzer acceptance requires zero flags on every tile. 0 write faults in all requests.
- Signed prefill fixtures `signed_b1`, `signed_b3`, `storage_layer0_b8` match in
  both transports. Both head fixtures match.
- Held-out 19-token prompt, outside the score, one request each: native 8.813,
  MMIO 8.561, DMA 8.649 delivered tok/s, all exact.
- Shell before and after: PL0 reference 99,999,999 Hz, idle and quiescent.
  Rollback restored `k26-starter-kits` with exit 0 ([`gen1-launch.log`](gen1-launch.log)).

## Environment recorded and not recorded

Recorded in [`model/manifest.json`](model/manifest.json): firmware
`c9ccc8b7…`, model `e00cf795…`, client, runtime libraries, drivers and runner
hashes, CPU 1,333,333 kHz. Each request records three pinned workers and
poll 0. Temperatures were 35.5 °C before and 33.6 °C after.

Not in the download: boot ID, OS and kernel version, CPU governor name,
per-thread affinity as observed, and throttling counters. These are required
by the fixed benchmark environment before a rate is scored. `libllama.so` and
`libggml-cpu.so` of `runtime-gen1` differ from the KHH1 libraries of the
[native rounding receipt](../operators/full-npu/target/rounding/README.md);
`libggml-base.so` and `libggml.so` are the same files.

## Files

| File | Content |
| --- | --- |
| [`model/runs.jsonl`](model/runs.jsonl) | 42 raw receipts, SHA-256 `7af0e7e3f84ed79149c6e0d5afff835144ded66e604fffc560715f0967364f22` |
| [`analysis.json`](analysis.json) | Coordinator's output of [`analyze_gen1.py`](analyze_gen1.py). Rerunning the analyzer on the raw receipts reproduced it byte for byte. |
| `head-*`, `prefill-*`, `host-*` | Shell state, fixture results and host snapshots around the run |
| [`gen1-command.txt`](gen1-command.txt), [`gen1-preflight.txt`](gen1-preflight.txt), [`gen1-launch.log`](gen1-launch.log) | Hash-pinned launch, staged artifact hashes, deployment and rollback log |
| [`excluded.sha256`](excluded.sha256) | Hashes of the 87 files kept out of Git: 42 runtime logs, 42 per-request JSON files already contained in `runs.jsonl`, 3 binary PFL traces |

Reproduce: `python3 analyze_gen1.py model/runs.jsonl | cmp - analysis.json`.
