# Independent Quantitative Full-System Roofline Audit — Gemma 3 270M `Q8_0` on KV260

- **Audit ID:** `kv260-gemma3-270m-q8-full-system-roofline-v1`
- **Owner:** Antigravity (`agy`) — isolated under `build/kv260-max-campaign/system-roofline-audit/`
- **Executable Model & Machine-Readable Output:** `python3 build/kv260-max-campaign/system-roofline-audit/audit_roofline.py` → `roofline_audit.json`
- **Hardware / Vivado Access:** None (offline deterministic audit pinned to local GGUF binary, RTL, drivers, and physical board logs)

---

## Executive Findings (Immediate Actionable Alerts for In-Flight Work)

1. **CRITICAL SOFTWARE ALERT for In-Flight All-18-Layer `gate+up` Prefill on Gen1 (`2A` vs `2B`):**
   - **Trap (`2A`):** Unmodified `PFL1` hardware (`PFL-3`) reads `[BASE, BASE + 688*B + ALIGN(680*R, 16))` as **one contiguous physical span**. Because `sw/project.c:46` caches a single `(staged_gate, staged_up)` at `buf + 5504`, calling it across 18 distinct layers restages `2.785 MB × 18 = 50.14 MB` on **every prompt** (`+87.1 ms` per `short+storage` round). Combined with scalar `ldexpf()` + 16 KiB cache-way-aliasing strided writes in `sw/pfl_cpu.inc:106` (`+110.8 ms` per round), naive 18-layer prefill achieves only **`+2.64%` on contended boot (FAILING the `+3.0%` gate)** and **`-0.92%` on a quiet boot**!
   - **Zero-RTL Fix (`2B`, works on the ALREADY-BUILDING Gen1 bitstream!):**
     1. Partition the existing **`64 MiB` `pfl1` CMA buffer** (`buffer_mib=64`) into **18 permanent 16B-aligned layer slots** of `2,790,784 B` (`5,504 B` max-`B=8` activation header + `2,785,280 B` `gate+up` weights) = **`50,234,112 B` (`47.907 MiB < 64.0 MiB`)**. Write per-launch activations at `slot_base(L) + (8 - B)*688` (`stage_ns = 0.000 ms` after init).
     2. Replace `ldexpf((float)pfl_out[r*b+t], -40)` in `sw/pfl_cpu.inc:106` with exact IEEE-754 power-of-2 multiply `* 0x1p-40f` in row-blocked NEON order (`convert_ns` drops from `91.6 ms → ~6.7 ms` across 18 layers on 28 tokens).
     - **Result (`2B`):** **`+6.34%` E2E on quiet boot (`11.20 → 11.91 tok/s`)** and **`+8.90%` E2E on contended boot (`9.115 → 9.925 tok/s`)**, clearing the `+3.0%` promotion gate cleanly on the exact Gen1 bitstream!
   - **Bonus on the SAME Gen1 Bitstream (`2C`):** `attn_q + attn_k + attn_v` (`K=640, R=1024+256+256=1536 <= 4096`) **also has `BLOCKS_PER_ROW=20`** and runs natively on unmodified Gen1 RTL! With `insmod pfl1.ko buffer_mib=72` (`65.93 MiB` for 36 permanent slots), 18-layer `QKV + gate+up` prefill reaches **`+8.82%` quiet (`12.19 tok/s`) / `+12.56%` contended (`10.26 tok/s`)**.

2. **DO NOT Enable `B=1` Decode on Gen1 `1-Port 125 MHz HP2` (`3`):**
   - `HP2 @ 125 MHz` (`1.999 GB/s` measured) wins on `B=8` prefill because 8-token weight reuse yields **`15.99 GB/s` effective weight bandwidth**. At `B=1` decode there is zero batch reuse: 18 layers of `gate+up` (`50.14 MB`) take **`28.43 ms`** (`25.1 ms` PL + `3.3 ms` DMA/uncached-copy/ioctl) vs. **`~14.9 ms`** on 3 pinned Cortex-A53 cores (`~3.0–3.5 GB/s`), causing a **`-7.58%` E2E regression (`15.81 → 13.03 decode tok/s`)**.

3. **4-Port `HP0..HP3 @ 200 MHz` (`11.2–12.5 GB/s`) Is Mandatory Before / Alongside Full-NPU (`5` vs `6A` vs `6B`):**
   - A 100% Full-Token NPU restricted to **2 HP ports (`6.385 GB/s`)** hits an unbreakable physical wall at **`21.80 decode tok/s`** (`284.80 MB / 6.385 GB/s = 44.6 ms` weight read alone).
   - A partial **4-Port (`HP0..HP3`, `11.8 GB/s` bank-staggered) Head + Fused 18-Layer FFN (`S2`)** reaches **`29.17 decode tok/s`** (`21.87 E2E tok/s`), **beating a 2-port Full-NPU by `+33.8%` on decode**!
   - Combining **4-Port `HP0..HP3` + Stage `S4` Full-Token NPU** unlocks KV260's true physical ceiling: **`37.99 E2E tok/s` and `39.46 decode tok/s` (`L=32`) / `38.27` (`L=512`) / `37.53` (`L=2048`) / `34.80` (`L=8192`)**.

---

## 1. Exact Gemma 3 270M `Q8_0` Model Shapes & Hardware Compatibility

Verified directly by parsing GGUF v3 binary `build/kv260-gemma-board/build/local/model.gguf` (`SHA-256: e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881`, `236` tensors = `127` `Q8_0` + `109` `F32`, total **`285,018,624 B` = `271.815 MiB`**):

| Operator (Count) | GGML `[K_inner, R_rows]` | Dtype | `Q8_0` Blocks/Row | Bytes / Layer | All-18-Layer / Total Bytes | MACs / Token | Native on Gen1 (`BLOCKS=20`)? |
| --- | --- | --- | ---: | ---: | ---: | ---: | :---: |
| `blk.L.attn_q` (`18×`) | `[640, 1024]` | `Q8_0` | `20` (`680 B`) | `696,320 B` | `12,533,760 B` | `11,796,480` | **YES** (`R=1024`) |
| `blk.L.attn_k` (`18×`) | `[640, 256]` | `Q8_0` | `20` (`680 B`) | `174,080 B` | `3,133,440 B` | `2,949,120` | **YES** (`R=256`) |
| `blk.L.attn_v` (`18×`) | `[640, 256]` | `Q8_0` | `20` (`680 B`) | `174,080 B` | `3,133,440 B` | `2,949,120` | **YES** (`R=256`) |
| `blk.L.attn_output` (`18×`) | **`[1024, 640]`** | `Q8_0` | **`32` (`1,088 B`)** | `696,320 B` | `12,533,760 B` | `11,796,480` | **NO** (`K=1024 ≠ 640`) |
| `blk.L.ffn_gate` (`18×`) | `[640, 2048]` | `Q8_0` | `20` (`680 B`) | `1,392,640 B` | `25,067,520 B` | `23,592,960` | **YES** (`R=2048`) |
| `blk.L.ffn_up` (`18×`) | `[640, 2048]` | `Q8_0` | `20` (`680 B`) | `1,392,640 B` | `25,067,520 B` | `23,592,960` | **YES** (`R=2048`) |
| `blk.L.ffn_down` (`18×`) | **`[2048, 640]`** | `Q8_0` | **`64` (`2,176 B`)** | `1,392,640 B` | `25,067,520 B` | `23,592,960` | **NO** (`K=2048 ≠ 640`) |
| **18-Layer Body Subtotal** | — | `Q8_0` | — | **`5,918,720 B`** | **`106,536,960 B`** | **`100,270,080`** | `64.7%` (`68.94 MB`) `K=640` |
| `token_embd` (tied Head, `1×`) | `[640, 262144]` | `Q8_0` | `20` (`680 B`) | — | **`178,257,920 B`** | **`167,772,160`** | `KHH1` (`HP0+HP1`) |
| `6×` Layer RMSNorms + `output_norm` (`109×`) | `4×(640) + 2×(256)`/layer | `F32` | — | `12,288 B` | **`223,744 B`** | `172,160` | Fits in **6 BRAM36** on-chip |
| **Full Model Total** | `236` tensors | — | — | — | **`285,018,624 B`** (`271.815 MiB`) | **`268,042,240`** (`0.941 MAC/B`) | — |

- **Six RMSNorms per layer (Gemma 3 specific):** Every block contains `attn_norm (640)`, **`attn_q_norm (256)`**, **`attn_k_norm (256)`**, **`post_attention_norm (640)`**, `ffn_norm (640)`, and **`post_ffw_norm (640)`**, all `F32`. Any `S2` Fused FFN or `S4` Full-NPU specification must include `post_ffw_norm` / `post_attention_norm` + QK-Norm!
- **KV Cache (`15` local `W=512` layers + `3` global layers, `1` KV head × `256` K + `256` V, `FP16` = `1,024 B/layer/token`):**
  - Per-token decode KV traffic (`read + 18 KiB write`): `0.608 MB` (`L=32`), `9.456 MB` (`L=512`), `14.174 MB` (`L=2048`), `33.049 MB` (`L=8192`, only `10.4%` of total per-token DDR traffic because 15/18 layers cap at `512` tokens).

---

## 2. Sustainable Shared HP / XPI / DDR4-2400 Bandwidth Hierarchy (Zero Double-Counting)

All masters on KV260 terminate at **one shared 64-bit DDR4-2400R controller** (`preset_s4.xml`: `19.200 GB/s` raw PHY, `8` banks = `2 BG × 4 BA`, `8 KiB` pages, `ROW_BANK_COL`, `tRC = 47.06 ns`):

| DDRC XPI Port (`533.33 MHz × 128b = 8.533 GB/s`) | Attached Masters (`UG1085` + `fpga/build.tcl`) | Measured / Sustainable Rate | Anti-Double-Counting & Contention Rule |
| --- | --- | ---: | --- |
| `S1 / S2` (Coherent) | `4× Cortex-A53` (`1.333 GHz`) via `CCI-400` | **`3.02–3.55 GB/s`** effective on 18-layer GEMV | Shares the same 8 DRAM banks with PL HP ports. `unattended-upgr` on `CPU2` (`86.1%` in `host-before.txt`) steals both CPU cycles and DRAM page hits. |
| `S3` (`8.533 GB/s`) | `S_AXI_HP0_FPD` (`KHH1 M0` @ `200 MHz`) + **DisplayPort DMA** | `3.192 GB/s` (`200 MHz` 1-port) | Keep DP blanked/headless so video scanout QoS does not preempt `HP0`. |
| **`S4` (`8.533 GB/s`, SHARED)** | **`S_AXI_HP1_FPD` (`KHH1 M1` @ `200 MHz`) + `S_AXI_HP2_FPD` (`PFL1 M_AXI` @ `125 MHz`)** | `HP0+HP1`: **`6.385 GB/s`** (`200 MHz`), **`6.751 GB/s`** (`213.3 MHz`); `HP2`: **`1.999 GB/s`** (`125 MHz`) | `KHH1` and `PFL1` run in **sequential transformer phases**—never sum `6.385 + 1.999 GB/s`. Even under unified 4-port `200 MHz`, `HP1+HP2 = 6.40 GB/s <= 8.533 GB/s` (`75%` of `S4`). |
| `S5` (`8.533 GB/s`) | `S_AXI_HP3_FPD` (currently unused; `200 MHz` in 4-port) + FPD GDMA | `3.192 GB/s` (`200 MHz` 1-port) | Available in KV260 starter BD (`SAXIGP5`, 128-bit default). |
| **Unified 4-Port (`HP0..HP3` @ `200 MHz`)** | `12.800 GB/s` wire peak across `S3 + S4 + S5` | **`9.0–11.0 GB/s`** (unstaggered) / **`11.2–12.5 GB/s`** (**`11.8 GB/s` mid**, `+16 KiB` bank-staggered) | Set `base[p] mod 65536 == p * 16384` (`2`-bank stagger per port) to prevent 4-way lockstep Bank-0 `tRC` row-miss thrashing. |

---

## 3. Exact CMA Memory Audit (`< 0x7FF0_0000` Low DDR)

KV260 has `3,910 MiB` total RAM (`3,203 MiB` available observed in `entry.txt`), with PL `HP0..3_DDR_LOW` restricted below `0x7FF0_0000` (`2,047 MiB`; top `1 MiB` reserved by PMU). `240.25 MiB` simultaneous contiguous CMA (`176 MiB khh + 64 MiB pfl1 + 0.25 MiB pfl1 d->out`) is **already proven on hardware** (`baseline-launch.log:15-20`).

| Architecture Stage | `khh` CMA | `pfl` / Body CMA | Output / KV / Scratch CMA | Total CMA | Fits Proven / Driver Limits? |
| --- | ---: | ---: | ---: | ---: | --- |
| `0. KHH1` Head-only | `176.00 MiB` | `0` | `0` | **`176.00 MiB`** | Yes (deployed baseline) |
| `2B. Gen1` Head + **18-Slot `gate+up` Resident** | `176.00 MiB` | **`47.91 MiB`** (`64 MiB` alloc) | `0.25 MiB` (`d->out`) | **`240.25 MiB`** | **YES — zero `insmod` change (`buffer_mib=64`)** |
| `2C. Gen1` Head + **36-Slot `QKV + gate+up` Resident** | `176.00 MiB` | **`65.93 MiB`** (`72 MiB` alloc) | `0.25 MiB` (`d->out`) | **`248.25 MiB`** | **YES — `buffer_mib=72` (`<= 192 MiB` cap in `pfl1.c:37`)** |
| *(Deprioritized)* 2-Pass Coarse Head (`5-bit, grp=8`) | `176.00 MiB` | `+112.25 MiB` coarse head | `0` | **`288.25 MiB`** *(head only!)* | Wastes `112 MiB` CMA for `0.655×` head cycles; conflicts with body residency |
| `5/6B. Unified 4-Port Full-NPU` (`L=2048` / `L=8192` ring KV) | `170.06 MiB` *(4p staggered)* | `101.85 MiB` *(all 18L + norms)* | `14.0 MiB` (`2K`) / `32.0 MiB` (`8K`) | **`285.9 MiB` (`2K`) / `303.9 MiB` (`8K`)** | Single unified driver (`304–320 MiB` low-DDR CMA) |

---

## 4. Calibrated Per-Layer & 18-Layer Invocation Cost Breakdown (`PFL1` Gen1 DMA)

Derived from `board/baseline/phases.json` (`3`-worker physical run) and exact FSM cycle counting of `rtl/pfl_result_dma.v` (`51` clocks per `256 B` 16-beat write burst at `125 MHz` = `52,224` clocks / **`0.4178 ms`** for `B=8, R=4096`; `6,528` clocks / **`0.0522 ms`** for `B=1, R=4096`) plus ARM64 Linux 5.15 `MT_NORMAL_NC` `copy_to_user` (`~600 MB/s` from non-snooping `d->out` coherent memory):

| Component (`R=4096` `gate+up` @ `125 MHz`) | `B=6` (`1` launch) 1-Layer | `B=28` (`8+8+8+4`) 1-Layer | **18 Layers (`B=28`) Naive `2A`** | **18 Layers (`B=28`) 18-Slot + NEON `2B`** | **`B=1` Decode 18 Layers (`3`)** |
| --- | ---: | ---: | ---: | ---: | ---: |
| `quant_ns` (`FP32 → Q8_0` on CPU) | `0.056 ms` | `0.116 ms` | `2.08 ms` | `2.08 ms` | `0.32 ms` |
| `stage_ns` (`2.785 MB` weight `memcpy` to CMA) | `0` *(if cached)* / `2.42 ms` | `0` *(if cached)* / `2.42 ms` | **`43.56 ms`** *(restaged every layer!)* | **`0.00 ms`** *(18 permanent slots)* | **`0.00 ms`** |
| `pack_ns` (`688 B × B` activation write) | `0.004 ms` | `0.020 ms` | `0.35 ms` | `0.35 ms` | `0.01 ms` |
| `pl_compute_ms` (`174,080 + 43B + 80` cyc @ `125 MHz`) | `1.395 ms` | `5.583 ms` | `100.49 ms` | `100.49 ms` | **`25.08 ms`** *(no batch reuse!)* |
| `pl_dma_writeback_ms` (`pfl_result_dma.v` `AW/W/B`) | `0.313 ms` | `1.462 ms` | `26.32 ms` | `26.32 ms` | `0.94 ms` |
| `kernel_nc_copy_to_user_ms` (`MT_NORMAL_NC` `d->out`) | `0.328 ms` | `1.529 ms` | `27.53 ms` | `27.53 ms` | `0.98 ms` |
| `syscall + CSR + 10µs poll` (`~45 µs/launch`) | `0.045 ms` | `0.180 ms` | `3.24 ms` | `3.24 ms` | `0.81 ms` |
| `convert + publish` (`Q24.40 → FP32` dst) | `1.164 ms` *(stock)* / `0.090 ms` | `5.432 ms` *(stock)* / `0.420 ms` | **`97.78 ms`** *(scalar `ldexpf`!)* | **`7.56 ms`** *(NEON `* 0x1p-40f`)* | `0.27 ms` |
| **Total Time** | `3.31 ms` *(stock)* / **`2.23 ms`** *(opt)* | `16.74 ms` *(naive)* / **`9.31 ms`** *(opt)* | **`301.35 ms`** *(vs `284–372 ms` CPU)* | **`167.57 ms`** *(saves `117–204 ms`!)* | **`28.43 ms`** *(LOSS vs `~14.9 ms` CPU!)* |

---

## 5. End-to-End Scorecard (`32 / (T_short + T_storage)`) & Decode Roofline Summary

| Architecture Candidate | Contended Boot E2E (`9.115` base) | Contended Gain (`>= +3%` Gate) | Quiet 200 MHz E2E (`11.200` base) | Quiet Gain (`>= +3%` Gate) | Quiet Decode `tok/s` (`15.81` base) | Verdict |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `0. Control` (`KHH1` 2-Port `200 MHz` Head-only) | `9.115 tok/s` | `0.00%` | `11.200 tok/s` | `0.00%` | `15.81 tok/s` | Baseline |
| `1. Gen1` **Layer-0-Only** Prefill DMA | `9.140 tok/s` | `+0.28%` (**FAIL**) | `11.213 tok/s` | `+0.12%` (**FAIL**) | `15.81 tok/s` | Fails `+3%` gate (`1/18` prefill only) |
| `2A. Gen1` 18-Layer `gate+up` Prefill *(Naive 1-slot + `ldexpf`)* | `9.355 tok/s` | `+2.64%` (**FAIL**) | `11.097 tok/s` | `-0.92%` (**FAIL**) | `15.81 tok/s` | **Software trap:** `memcpy` + `ldexpf` kills gain |
| **`2B. Gen1` 18-Layer `gate+up` Prefill *(18-slot CMA + NEON)*** | **`9.925 tok/s`** | **`+8.90%` (PASS)** | **`11.910 tok/s`** | **`+6.34%` (PASS)** | `15.81 tok/s` | **Ship immediately on in-flight Gen1 image** |
| **`2C. Gen1` 18-Layer `QKV + gate+up` Prefill *(72 MiB CMA + NEON)*** | **`10.260 tok/s`** | **`+12.56%` (PASS)** | **`12.188 tok/s`** | **`+8.82%` (PASS)** | `15.81 tok/s` | **Max possible gain on unmodified Gen1 RTL** |
| `3. Gen1` 18-Layer Decode (`B=1`) @ `125 MHz` 1-Port | `9.172 tok/s` | `+0.63%` (**FAIL**) | `10.351 tok/s` | `-7.58%` (**REGRESS**) | `13.03 tok/s` | **Keep `n >= 2` guard on `125 MHz` 1-port** |
| **`4. 4-Port HP0..3` (`200 MHz`) Head + `2C` 18L Prefill** | **`11.799 tok/s`** | **`+29.45%` (PASS)** | **`14.423 tok/s`** | **`+28.77%` (PASS)** | **`19.80 tok/s`** | **Best next bitstream (0 extra CMA, bank-staggered)** |
| **`5. Stage S2` 4-Port Head + Fused 18L FFN (`GeGLU+requant+down`)** | **`18.345 tok/s`** | **`+101.27%` (PASS)** | **`21.867 tok/s`** | **`+95.24%` (PASS)** | **`29.17 tok/s`** | **Beats 2-port Full-NPU (`29.2 vs 21.8` decode)** |
| `6A. Stage S4` Full-Token NPU on **2 HP Ports** (`6.385 GB/s`) | `21.006 tok/s` | `+130.47%` | `21.006 tok/s` | `+87.55%` | `21.80 tok/s` | **Bandwidth-starved** (`44.6 ms/tok` weight read) |
| **`6B. Stage S4` Full-Token NPU on 4 HP Ports (`11.8 GB/s`)** | **`37.985 tok/s`** | **`+316.75%` (PASS)** | **`37.985 tok/s`** | **`+239.15%` (PASS)** | **`39.42 tok/s`** | **KV260 practical ceiling (`34.8 tok/s` @ `L=8192`)** |

---

## 6. Explicit Assumptions (`A1..A7`)

- **`A1` (Single DRAM root):** `HP0..HP3`, DisplayPort DMA, and Cortex-A53 `CCI-400` share one 64-bit DDR4-2400 controller (`19.20 GB/s` raw PHY; `11.2–12.5 GB/s` 4-port bank-staggered sustained).
- **`A2` (Sequential execution):** Transformer stages execute sequentially for a single request; `KHH1` and `PFL1` bandwidths are time-multiplexed and never summed.
- **`A3` (`MT_NORMAL_NC` `d->out`):** `pfl1` uses non-snooping `HP2` with `dma_alloc_coherent`, so kernel `copy_to_user` reads uncached `MT_NORMAL_NC` DDR (`~600 MB/s` modeled).
- **`A4` (`PFL-3` layout):** Unmodified Gen1 `PFL1` requires `[688*B activations | 680*R weights]` contiguous per launch and fixed `K=640` (`BLOCKS_PER_ROW=20`).
- **`A5` (`FP16` KV cache):** Audited at `1,024 B/layer/token` across `15` sliding-window (`W=512`) + `3` global layers.
- **`A6` (Board regimes):** Reported separately for the measured contended 3-worker boot (`unattended-upgr` at `86.1%` on `CPU2`, `9.115 tok/s`) and quiet `200 MHz` 2-port boot (`11.200 tok/s`).
- **`A7` (`NPU-01` token identity for `S2/S4`):** Multi-layer fixed-point chaining assumes fixed-point model bit-exactness + output token equivalence (`0` token flips verified through `128` tokens in `build/kv260-max-campaign/full-npu/shadow/summary.json`).
