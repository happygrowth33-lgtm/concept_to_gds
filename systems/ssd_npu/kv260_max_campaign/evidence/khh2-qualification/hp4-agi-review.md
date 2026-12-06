# Independent 4-Port (`HP0..HP3`) KV260 Hardware & Bandwidth Review

**Verdict: GO at `200 MHz` (`S_AXI_HP0..3_FPD` = `SAXIGP2..5` @ 128-bit), with 16 KiB per-port buffer bank-staggering in host staging.**
Expected sustained 4-port DDR4 throughput is **`11.2–12.5 GB/s`** (`1.75×–1.96×` over 200 MHz 2-port `6.385 GB/s`), projecting **`12.80–13.18` whole-Gemma tok/s** (`+14.3%–17.7%` vs. `11.20` tok/s at 200 MHz; `+12.4%–15.8%` vs. `11.38` tok/s at 213.33 MHz).

---

## 1. Pinned Local Evidence Inspected

| Artifact | Local Path | SHA-256 | Key Hardware Fact Extracted |
| --- | --- | --- | --- |
| KV260 SOM 1.4 preset | `build/kv260-pulse-counter.lWUTNfNe/board-store/boards/Xilinx/kv260_som/1.4/preset_s4.xml` | `74ed5380...b80e2` | `DDR4_2400R`, `64 Bit` bus (`4×x16`), `ECC=Disabled`, `BG=1` (2 BGs), `BA=2` (4 banks/BG = **8 banks total**), `COL=10` (`8 KiB` page), `BRC_MAPPING=ROW_BANK_COL`, `tRC=47.06 ns`, `TOPSW_MAIN=533.33 MHz`. |
| KV260 Carrier 1.3 preset | `build/kv260-pulse-counter.lWUTNfNe/board-store/boards/Xilinx/kv260_carrier/1.3/preset.xml` | `db7870d0...77b15` | Enables PS `DISPLAYPORT` (`Dual Lower` GT lanes); neither SOM nor carrier preset locks `SAXIGP2..5`. |
| Starter-kit BD (`k26-starter-kits`) | `build/kv260-pulse-counter.lWUTNfNe/board-source/kv260/platforms/vivado/kv260_ispMipiRx_vcu_DP/scripts/config_bd.tcl` | `2db1fbd6...a8206` | Lines 28–48: **all `SAXIGP0..6` (`HPC0/1, HP0..3, LPD`) are enabled (`{1}`) at `{128}`-bit width** in the KV260 boot platform. |
| Validated PS BD JSON | `build/kv260-q8-burst/build/kv260-bd.U80yaImK/design.bd` | `411b48fa...c76f48` | `TOPSW_MAIN ACT_FREQMHZ = 533.328003 MHz` (`8.533 GB/s` per 128-bit FPD switch trunk); `PL0 = 99.999001 MHz`. |
| 2-port 200 MHz physical | `build/kv260-max-campaign/khh1-img-01/physical/device-result.json` | `55a9952f...fb95e3` | `6.3846 GB/s` (`99.76%` of `6.400 GB/s` wire max), `27.97 ms/head`, `11.200 tok/s` (`+20.9%` vs CPU). |
| 2-port 213.3 MHz physical | `build/kv260-max-campaign/khh1-img-02-213m/physical/{device,model}-result.json` | `2e77d0e5...` / `5dc346b7...` | `6.7511 GB/s` (`98.89%` of `6.827 GB/s` wire max), `26.44 ms/head`, `11.383 tok/s`, `mean_itl = 61.70 ms`, WNS `+0.032 ns`. |

---

## 2. Exact `HP2` & `HP3` Availability, AFI Width, and XPI / DDRC Bottlenecks

1. **Vivado & Live-Overlay AFI Availability (`HP2 = SAXIGP4`, `HP3 = SAXIGP5`):**
   - Enable on `zynq_ultra_ps_e` via `CONFIG.PSU__USE__S_AXI_GP4 {1}`, `CONFIG.PSU__SAXIGP4__DATA_WIDTH {128}`, `CONFIG.PSU__USE__S_AXI_GP5 {1}`, `CONFIG.PSU__SAXIGP5__DATA_WIDTH {128}`, clocking `saxihp2_fpd_aclk` and `saxihp3_fpd_aclk` from `fabric_clock/clk_out1` and mapping `ps/SAXIGP4/HP2_DDR_LOW` and `ps/SAXIGP5/HP3_DDR_LOW` (`0x0000_0000`, `2G`). Keep allocations below `0x7FF0_0000` (PMU reserved `0x7FF0_0000..0x7FFF_FFFF`, `vivado.log:150`).
   - **Runtime AFI width safety:** Because `bench.dts` loads bitstreams without reflashing QSPI `BOOT.BIN` or invoking `xlnx,afi-fpga`, `AFIFM4` (`0xFD3A0000`, `HP2`) and `AFIFM5` (`0xFD3B0000`, `HP3`) retain boot FSBL settings. Both the hardware reset default (`RDCTRL.FABRIC_WIDTH = 2'b00` = `128-bit`, UG1087) and the KV260 starter-kit BD (`config_bd.tcl:32-33,46-47`) configure `HP2` and `HP3` as **128-bit**, matching `HP0/HP1`. *(Optional hardening: add `afi0` `compatible = "xlnx,afi-fpga"` with 128-bit `config-afi` if non-starter boot images are ever used.)*

2. **FPD Switch / DDRC XPI Port Sharing (`UG1085` Ch. 15/17 — `HP1` + `HP2` Share `S4`):**
   - The 4 FPD HP ports map onto **3** (not 4) 128-bit `@ 533.328 MHz` (`8.533 GB/s`) DDRC XPI ports:
     - **`S3` (`8.533 GB/s`):** `S_AXI_HP0_FPD` + PS DisplayPort DMA *(keep DP headless/blanked so video scanout does not contend with `HP0`)*
     - **`S4` (`8.533 GB/s`, SHARED):** **`S_AXI_HP1_FPD` + `S_AXI_HP2_FPD` share one XPI port**
     - **`S5` (`8.533 GB/s`):** `S_AXI_HP3_FPD` + FPD GDMA (idle)
   - **Impact:** At `200 MHz` (`3.20 GB/s/port`), `HP1 + HP2 = 6.40 GB/s <= 8.533 GB/s` (`75%` of `S4`), so **`S4` does NOT cap `200 MHz`**, though arbitration jitter on `S4` makes `HP1/HP2` slightly slower than `HP0/HP3` (and hard-caps `HP1+HP2` above `266 MHz`).

3. **CRITICAL 8-Bank `ROW_BANK_COL` Thrashing Trap in `KHH2-3` (Host Offset Fix):**
   - KV260's x16 DDR4-2400 has only **8 total banks** (`BG=1, BA=2`) with `8 KiB` pages (`COL=10 × 8 B`) under `ROW_BANK_COL` (`COL=[12:3]`, `BANK/BG=[15:13]` covering `64 KiB`, `ROW=[31:16]`).
   - In `KHH2-3`, full-head per-port length is `688 + 680 × 65,536 = 44,565,168 B` (`0x02A8_02B0`). Because **`44,565,168 mod 65,536 = +688 B` (`< 8 KiB`)**, back-to-back partition packing places all 4 ports inside **Bank 0 at different rows simultaneously**, marching in lockstep across `Banks 0..7` and triggering `tRC = 47.06 ns` row-miss precharge/activate thrashing!
   - **Recommendation (zero RTL change):** Align/stagger each port's buffer start in the host DMA allocation so **`base[p] mod 65,536 == p * 16,384`** (`+16 KiB` = 2-bank offset per port, e.g., partition stride `0x02A8_4000 = 44,580,864 B`, costing only `48 KiB` padding). Every port then streams from a disjoint bank pair (`{0,1}`, `{2,3}`, `{4,5}`, `{6,7}`).

---

## 3. Achievable Throughput & End-to-End Gemma Token/s Bounds

From the two measured 2-port anchors (`200 MHz`: `27.97 ms` head, `62.7 ms` ITL; `213.3 MHz`: `26.44 ms` head, `61.70 ms` ITL, `480.6 ms` prefill), non-head CPU decode execution across the 18 transformer layers is pinned at **`35.0–35.3 ms/token`**.

| Configuration (`178.26 MB` tied head) | Wire Peak | DDR4 / XPI Bound | Head `ioctl` Latency | Decode ITL (`+35.26 ms` CPU) | 2-Prompt Campaign (`32` tok) | Gain vs. 200 MHz 2-Port (`11.20`) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Measured 2-port @ 200 MHz (`khh1-img-01`)** | `6.400 GB/s` | `6.385 GB/s` *(meas.)* | `27.97 ms` *(meas.)* | `~62.7 ms` (`15.9 tok/s`) | **`11.20 tok/s`** *(meas.)* | Baseline (`1.000×`) |
| **Measured 2-port @ 213.3 MHz (`khh1-img-02`)** | `6.827 GB/s` | `6.751 GB/s` *(meas.)* | `26.44 ms` *(meas.)* | `61.70 ms` (`16.2 tok/s`) | **`11.38 tok/s`** *(meas.)* | `+1.63%` |
| **4-port (`HP0..3`) @ 200 MHz, un-staggered banks** | `12.800 GB/s` | `9.0–11.0 GB/s` | `16.2–19.8 ms` | `51.5–55.1 ms` | `12.31–12.79 tok/s` | `+9.9%` to `+14.2%` |
| **4-port (`HP0..3`) @ 200 MHz, 16 KiB bank-staggered** | `12.800 GB/s` | **`11.2–12.5 GB/s`** | **`14.3–15.9 ms`** | **`49.6–51.2 ms` (`19.5–20.2 tok/s`)** | **`12.80–13.18 tok/s`** | **`+14.3%` to `+17.7%`** |
| *Theoretical $\infty$ GB/s head-only Amdahl limit* | $\infty$ | *`19.2 GB/s` raw PHY* | `0.00 ms` | `35.26 ms` (`28.4 tok/s`) | *`~16.26 tok/s` max* | *`+45.2%` ceiling* |

---

## 4. Concrete Recommendations for `KHH2`

1. **Target `200.0 MHz` first (not `213.3 MHz`):** `khh1-img-02-213m` closed with only `+0.032 ns` WNS (`vivado.log:92`) due to unpipelined `DSP48E2` `MREG=0/PREG=0` paths (`DPOP-3/4`), and 4 SmartConnects + 4 tiles (~27k LUTs) increase routing congestion. `200 MHz` (`12.80 GB/s` wire peak) already sits right at KV260's practical 64-bit DDR4-2400 8-bank sustained ceiling (`~12–14 GB/s`).
2. **Stagger host partition offsets by `+16 KiB` (`p * 16 KiB mod 64 KiB`):** Eliminates 4-way lockstep bank conflicts under `ROW_BANK_COL` in software with zero RTL changes.
3. **Keep DisplayPort idle/blanked during timed runs:** Prevents DP scanout DMA from stealing `S3` QoS priority from `HP0`.
4. **Next campaign after `KHH2`:** Even at `12.5 GB/s`, the tied LM-head drops to `~14.3 ms` while the 18 CPU transformer layers take `~35.3 ms/token` (`71%` of decode ITL); offloading the `106.5 MB/tok` layer projections onto the same 4-port engine is the high-leverage follow-on.
