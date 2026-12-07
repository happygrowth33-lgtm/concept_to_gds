# KV260 PFL1 DMA Output Readback Analysis

Independent deterministic offline analysis of PFL1 DMA output readback across the frozen **Gen1** physical cohort (`gen1/model/runs.jsonl` + 42 raw `.stderr` group files), the collected **Gen2** multilayer physical cohort (`board/gen2/model`, 32 raw group files), and the collected **Gen3** physical qualification raw group capture (`board/gen3-rejected-5IIWqu1u/model`, 5 completed raw group files). No board, Vivado, benchmark, or RTL files were invoked or modified.

## 1. Counter Semantics and Byte-Count Sources

| Field | Exact Source | Scope and Exclusions |
|---|---|---|
| `PFL_RETURN.out_copy_ns` | `struct pfl1_transfer.result_copy_ns` (`sw/driver/pfl1_command.inc:141-158`, `ktime_get_ns()` `CLOCK_MONOTONIC`) | Kernel wall time executing `copy_to_user()` from `d->out` (`dma_alloc_coherent` -> ARM64 `MT_NORMAL_NC` in DMA mode) or `kvmalloc_array` `result[]` (`MT_NORMAL` in MMIO mode) into userspace `pfl_out[4096*8]`. Includes first-touch user BSS page faults on `pfl_out` (`~0.276 ms` across 64 × 4 KiB pages on tile 0 of a fresh process). Strictly excludes `device_ns` (`s->command_ns`: `START` to `DONE`, including PL DMA writes), `return_ns` (`s->readback_ns`: CSR counter reads + `dma_rmb()` or MMIO `readl` loop), `kernel_other_ns` (`kernel_ns - device_ns - return_ns - out_copy_ns >= 0`), userspace `convert_ns`, and `publish_ns`. |
| `PFL_LAUNCH.result_bytes` | `struct pfl1_stats.result_bytes` (`sw/driver/pfl1_command.inc:107`) | Kernel byte count `idx * sizeof(s64) = row_count * token_count * 8` passed to `copy_to_user` (`32,768 * batch` B for 4,096-row FFN `gate+up`; `0` in native arm). |
| `PFL_RETURN.write_bytes`, `QKV_LAUNCH.write_bytes` | Hardware PL AXI DMA CSR `WRITE_BYTES` (`readl(d->regs + 0x44)`, `sw/driver/pfl1_command.inc:74`) | Physical bytes written over `S_AXI_HP2_FPD` to `d->out_dma`, checked by `pfl_dma_valid() == 8 * rows * batch` (`32,768 * batch` B for FFN; `12,288 * batch` B for 1,536-row QKV; `0` in MMIO mode). |
| `PFL_RETURN.pio_words` | `struct pfl1_stats.result_words` (`sw/driver/pfl1_command.inc:108`) | 32-bit MMIO `readl`s from CSR `RESULTS` (`0x40000`) in MMIO mode (`8,192 * batch` words = `32,768 * batch` B; `0` in DMA mode). |
| Gen3 `QKV_LAUNCH` post-fabric bound | `ioctl_ns - (cycles * 8 ns)` (`qkv_cpu.inc:98-102`, `125 MHz` PL clock) | Gen3 QKV calls the identical `PFL1_TRANSFER` ioctl and `copy_to_user` from `d->out`, but `qkv_cpu.inc` omits a `PFL_RETURN` line. `QKV` `out_copy_ns` is therefore **not** fabricated as a direct counter; `ioctl_ns - 8*cycles` bounds `qkv_out_copy_ns + poll_wakeup_ns + return_ns + syscall_ns` strictly inside `project()` before userspace `audit`. |
| Eligible layer geometry | `gen2_trial.py:87`, `gen3_trial.py:101-102` | Gemma 3 270M has 18 blocks (`0..17`), but in 16-token greedy generation block 17 slices to 1 token (`n = 1 < 2`) before FFN. Thus `PFL_LAYERS=18` executes **17** FFN prefill layers (`0..16`), whereas `PFL_QKV_LAYERS=18` executes **all 18** QKV prefill layers (`0..17`). |

## 2. Measured Medians by Prompt and Active Layers (Gen1, Gen2, Gen3)

Rates report both decimal **MB/s** (`10^6` B/s) and binary **MiB/s** (`2^20` B/s). Per-request totals for all `42 + 32 + 5 = 79` physical requests are archived in [`readback-analysis.json`](readback-analysis.json).

### Gen1 Timed Medians (6 rounds, layer-0 `gate+up`) & Holdout

| Prompt (`n`), Arm | Active Layers | `result_bytes` / `write_bytes` | Median `out_copy_ns` | Effective Rate (MB/s · MiB/s) | Steady Tiles `1..3` (MB/s) | Share of `prefill_s` / `elapsed_s` | Actual Delivered / Post-First (tok/s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `short` (`6`), Native | 0 | `0` / `0` | `0.000 ms` | — | — | `0.00%` / `0.00%` | `11.8308` / `13.6401` |
| `short` (`6`), MMIO | 1 FFN | `196,608` / `0` | `0.288 ms` | `682.29` · `650.68` | — | `0.11%` / `0.02%` | `11.6788` / `13.5958` |
| `short` (`6`), DMA | 1 FFN | `196,608` / `196,608` | **`1.608 ms`** | **`122.28`** · `116.62` | — | `0.62%` / `0.12%` | `11.8421` / `13.6905` |
| `storage` (`28`), Native | 0 | `0` / `0` | `0.000 ms` | — | — | `0.00%` / `0.00%` | `7.4342` / `13.4136` |
| `storage` (`28`), MMIO | 1 FFN | `917,504` / `0` | `0.523 ms` | `1,754.01` · `1,672.76` | `4,232.92` | `0.05%` / `0.02%` | `7.3046` / `13.3720` |
| `storage` (`28`), DMA | 1 FFN | `917,504` / `917,504` | **`7.147 ms`** | **`128.39`** · `122.44` | `134.02` | `0.69%` / `0.33%` | `7.4039` / `13.3245` |
| `holdout` (`19`, 1 req), MMIO | 1 FFN | `622,592` / `0` | `0.483 ms` | `1,288.24` · `1,228.56` | — | `0.08%` / `0.03%` | `8.5612` |
| `holdout` (`19`, 1 req), DMA | 1 FFN | `622,592` / `622,592` | **`4.706 ms`** | **`132.30`** · `126.17` | — | `0.78%` / `0.25%` | `8.6494` |

### Gen2 Timed Medians (3 rounds, multilayer DMA sweep) & Holdout

| Prompt (`n`), Arm | Active FFN Layers | `write_bytes` | Median `out_copy_ns` | Effective Rate (MB/s · MiB/s) | Steady Tiles `>=1` (MB/s) | Share of `prefill_s` / `elapsed_s` | Actual Delivered / Post-First (tok/s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `short` (`6`), `L0` | 0 | `0` | `0.000 ms` | — | — | `0.00%` / `0.00%` | `11.6780` / `13.5185` |
| `short` (`6`), `L1` | 1 | `196,608` | `1.581 ms` | `124.37` · `118.61` | — | `0.63%` / `0.12%` | `11.7909` / `13.6048` |
| `short` (`6`), `L4` | 4 | `786,432` | `5.929 ms` | `132.64` · `126.50` | `137.57` | `2.30%` / `0.43%` | `11.7622` / `13.6205` |
| `short` (`6`), `L18` | **17** | `3,342,336` | **`25.458 ms`** | **`131.29`** · `125.21` | `131.82` | **`9.03%` / `1.79%`** | `11.3833` / `13.4169` |
| `storage` (`28`), `L0` | 0 | `0` | `0.000 ms` | — | — | `0.00%` / `0.00%` | `7.3919` / `13.2679` |
| `storage` (`28`), `L1` | 1 | `917,504` | `6.714 ms` | `136.65` · `130.32` | `141.25` | `0.66%` / `0.32%` | `7.4974` / `13.4591` |
| `storage` (`28`), `L4` | 4 | `3,670,016` | `26.191 ms` | `140.12` · `133.63` | `142.40` | `2.58%` / `1.23%` | `7.5664` / `13.5260` |
| `storage` (`28`), `L18` | **17** | `15,597,568` | **`111.431 ms`** | **`139.98`** · `133.49` | `140.33` | **`11.57%` / `5.36%`** | `7.7024` / `13.4813` |
| `holdout` (`19`, 1 req), `L18` | **17** | `10,584,064` | **`75.694 ms`** | **`139.83`** · `133.35` | — | — | `8.8932` (`L0`: `8.8535`) |

### Gen3 Physical Qualification Raw Group Files (`board/gen3-rejected-5IIWqu1u`, `timed_rounds: 0`)

Gen3 aborted in qualification on request 5 (`0-holdout-q18-scalar-qualify`) due to 1 KHH1 decode fallback (`0` errors, `16/16` exact tokens). Kernel `out_copy_ns` and `QKV_LAUNCH.ioctl_ns` finish inside `project()` *before* userspace `PFL_VERIFY=1` audit/trace I/O; application `elapsed_s` includes `audit_ns` and is not a timed rate.

| Raw Group File | Layers (FFN + QKV) | FFN `write_bytes` | QKV `write_bytes` | Total DMA Bytes | FFN `out_copy_ns` (Rate) | QKV `ioctl - 8*cycles` Bound (Rate) |
|---|---|---|---|---:|---:|---:|
| `0-short-q18-scalar-qualify` | `17 + 18` | `3,342,336` | `1,327,104` | `4,669,440` | `28.118 ms` (`118.87 MB/s`) | `12.450 ms` (`106.60 MB/s`) |
| `0-short-q18-neon-qualify` | `17 + 18` | `3,342,336` | `1,327,104` | `4,669,440` | `23.416 ms` (`142.74 MB/s`) | `10.038 ms` (`132.20 MB/s`) |
| `0-storage-q18-scalar-qualify` | `17 + 18` | `15,597,568` | `6,193,152` | `21,790,720` | `114.614 ms` (`136.09 MB/s`) | `66.746 ms` (`92.79 MB/s`) |
| `0-storage-q18-neon-qualify` | `17 + 18` | `15,597,568` | `6,193,152` | `21,790,720` | **`119.175 ms` (`130.88 MB/s`)** | **`49.421 ms` (`125.31 MB/s`)** |
| `0-holdout-q18-scalar-qualify` | `17 + 18` | `10,584,064` | `4,202,496` | `14,786,560` | `74.746 ms` (`141.60 MB/s`) | `31.095 ms` (`135.15 MB/s`) |

## 3. AGY R12 Evaluation, LLC/CMA Distinction, and Speculative vs Actual Throughput

1. **AGY R12 Check (`~125 MB/s`, `~128 ms / 18 layers`):**
   - **Rate confirmed (`4.67×` slower than prior offline `600 MB/s` assumption):** Gen1 `storage` DMA readback (`917,504 B`) measures **`7.147 ms` (`128.39 MB/s` decimal / `122.44 MiB/s` binary)**, and `short` (`196,608 B`) measures **`1.608 ms` (`122.28 MB/s` / `116.62 MiB/s`)**.
   - **18-layer cost refined by physical Gen2/Gen3 data:** Naive `18 × 7.147 ms = 128.64 ms` matches R12's arithmetic for `storage`. In actual 16-token generation (`Gen2 L18`), only **17** FFN layers execute (`15,597,568 B`) and only layer-0 tile-0 incurs the `~0.276 ms` first-touch user BSS page fault on `pfl_out[4096*8]`, yielding **`111.431 ms` (`139.98 MB/s`)** on `storage` and **`25.458 ms` (`131.29 MB/s`)** on `short` (`136.701 ms` per `short + storage` round). Adding 18 QKV layers in `Gen3 q18-neon` (`21,790,720 B` total on `storage`) raises `storage` FFN `out_copy_ns` (`119.175 ms`) plus QKV post-fabric ioctl time (`49.421 ms`) to `~168.6 ms`.
2. **Distinguishing CMA vs `MT_NORMAL_NC` vs A53 L2 / "LLC" Hypotheses:**
   - **CMA physical DRAM bottleneck — REFUTED by measured KV260 rates:** On the same low-DDR (`< 2 GiB`) CMA pool, CPU write-combining stores into `pfl1` `dma_mmap_coherent` (`stage_ns`) sustain **`1,166.54 MB/s`**, single-port PL `HP2` reads sustain **`~1,581 MB/s`** (`11,995.60 MB/s` on 4-port KHH2), and cacheable CMA (`/dev/dma_heap/reserved` `MT_NORMAL` + `DMA_BUF_IOCTL_SYNC` in `board/resident/estimate.json`) sustains **`2,164.24 MB/s`** (`2,161.66 MB/s` sync-inclusive).
   - **ARM64 `MT_NORMAL_NC` CPU load stall — CONFIRMED:** `pfl1_probe` (`sw/driver/pfl1.c:219,269`) requires a non-coherent DT node on non-snooping `S_AXI_HP2_FPD` and allocates `d->out` with `dma_alloc_coherent`, which ARM64 Linux maps as `MT_NORMAL_NC` (`pgprot_dmacoherent`). Unlike coalesced stores, loads from `MT_NORMAL_NC` during `copy_to_user` cannot allocate cache lines or trigger hardware prefetching on the in-order Cortex-A53 (`1.333 GHz`), stalling `~110–130 ns` per 16-byte load (`122–143 MB/s`). By contrast, Gen1 MMIO's `kvmalloc_array` `MT_NORMAL` `copy_to_user` sustains **`1,754.01 MB/s`** whole-request on `storage` and **`4,232.92 MB/s`** across L2-warm tiles `1..3` (`256 KiB` tile inside the `1 MiB` A53 L2).
   - **ZynqMP "LLC" / Coherency vs Streaming DMA — ARCHITECTURAL & SPECULATIVE:** ZynqMP (XCZU5EV) has **no system-level DDR LLC** outside the `1 MiB` shared A53 L2 behind `CCI-400`. `S_AXI_HP2_FPD` bypasses `CCI-400`. Switching to `S_AXI_HPC0/1_FPD` (CCI-400 snoop-invalidation, not L2 allocation) or `S_AXI_ACP_FPD` (`1 MiB` L2 contended by 3 worker threads) requires a Vivado BD/DTBO rebuild; software streaming DMA on `HP2` (`MT_NORMAL` CMA + `dma_sync_single_for_cpu` `DC CIVAC`) requires driver ownership changes and remains unmeasured on `pfl1`. Resident full-decoder PL execution (`op16`/`op17`) eliminates per-layer `copy_to_user` entirely.
3. **Actual Paired Round Throughput (`32 / (short + storage)`) vs Speculative Ceteris-Paribus Bounds:**
   - **Gen1 (6 rounds, diagnostic contended):** Actual median delivered tok/s is **Native `9.1409`**, **MMIO `8.9979`**, **DMA `9.0865`** (`13.4644` post-first-token). Even if `out_copy_ns` (`8.722 ms/round`) were `0`, DMA rises by **`+0.251%`** (`9.1093 tok/s`, cacheable-rate bound `9.1077 tok/s`, `+0.233%`), still below Native.
   - **Gen2 (3 rounds, diagnostic contended):** Actual median delivered tok/s is **`L0` `9.0905`**, **`L1` `9.1640`**, **`L4` `9.2205`**, **`L18` `9.1909`** (`13.4410` post-first-token). On `L18` (`136.701 ms/round` `out_copy_ns`), the speculative ceteris-paribus ceiling is **`9.5587 tok/s` (`+4.002%`)** at zero readback copy and **`9.5280 tok/s` (`+3.668%`)** at measured cacheable copy speed (before accounting for cache-invalidation/CCI costs or `83.38 ms` cold weight staging).

## 4. Production Reservation: `op6` (`LEGACY_LINEAR`)

- **Current Production Contract (`no changes made`):** In `designs/gemma_decoder/rtl/gemma_decoder_kv260.sv:41,59`, `designs/gemma_decoder/rtl/gemma_pfl_endpoint.v:26`, and `designs/gemma_decoder/compile_program.py:15`, opcode `6` (`linear` / `LEGACY_LINEAR`, signed-Q40 DMA output projection) remains wired into `selected_projection` and advertised in `BUILT_OPS = 32'h00035ffe` (`CSR 0x0074` bit 6 = `0x40`, alongside `op7` `from_q40` bit 7 = `0x80`) under signature `0x47444501` and exact profile `0x01080007` (which retires `0` `op6` commands, using `op16` `EXACT_LINEAR` and `op17` `EXACT_FFN`).
- **Reserved Removal Gate:** `op6` may **only** be removed from production together with:
  1. A synchronized `OP_MASK` (`CSR 0x0074` / `BUILT_OPS`) and signature/profile version update across RTL (`gemma_decoder_kv260.sv`, `gemma_decoder_control.v`), packagers (`prepare_system.py`, `fpga/kv260/freeze.py`), and verifiers (`gemma_decoder_kv260_tb.sv`, `resident/mmio_replay.cpp`), and
  2. A standalone regression proving exact-profile decode closure and clean fail-closed unsupported-opcode fault retirement when `op6` is issued, while preserving standalone PFL1 Q40 consumers.

## 5. Deterministic Reproduction

From the worktree root:

```sh
python3 -B -m unittest discover -s systems/ssd_npu/kv260_dma_evolve/readback -p 'test_*.py' -v

python3 -B systems/ssd_npu/kv260_dma_evolve/readback/measure_readback.py \
  --gen1-raw-dir ../board/gen1/model \
  --gen2 ../board/gen2 \
  --gen3 ../board/gen3-rejected-5IIWqu1u \
  --cma-estimate ../board/resident/estimate.json \
  | cmp - systems/ssd_npu/kv260_dma_evolve/readback/readback-analysis.json
```
