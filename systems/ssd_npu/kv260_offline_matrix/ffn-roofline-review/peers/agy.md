# Antigravity initial

Provider opinion, archived for attribution. [Numerical corrections](README.md).

**1. Arithmetic & Rooflines**
* **Q8_0 Intensity:** $32\text{ MAC}/34\text{ B} = 0.9412\text{ MAC/B}$ ($70.78\text{M}/75.20\text{M}$).
* **Stream Ceiling:** 16 raw B/cycle/HP $\Rightarrow 15.059\text{ MAC/cycle/HP}$; $4\times 128\text{b} = 64\text{ B/cycle} \Rightarrow 60.235\text{ MAC/cycle}$ max.
* **Current RTL:** Layer 0 gate+up ($2,621,440\text{ MAC}$) in 174,134 / 87,094 / 43,574 cycles $\approx 15.05 / 30.10 / 60.16\text{ MAC/cycle}$ (near-ideal $\text{II}=1$ stream). With 25% source stalls (58,433 cycles), effective $\text{II}\approx 1.34$ ($44.86\text{ MAC/cycle}$).
* **Clock & BW Knees ($B$ = sustained DDR GB/s):**
  * **Common clock $f_c$:** Knee $K = 0.9412 \cdot \min(64, B/f_c)\text{ MAC/cycle}$. At $125\text{ MHz}$ ($8.0\text{ GB/s}$ 4-HP ceiling) vs $200\text{ MHz}$ ($12.8\text{ GB/s}$ ceiling): if $B = 6.751\text{ GB/s}$ (2-port reference; 4-port FFN BW unmeasured), knees are $50.83\text{ MAC/cycle}$ ($125\text{ MHz}$) and $31.77\text{ MAC/cycle}$ ($200\text{ MHz}$)—200 MHz gives zero batch-1 speedup once $B \le 8.0\text{ GB/s}$.
  * **Decoupled ($f_{\text{fab}}, f_{\text{eng}}$):** Async FIFOs decouple burst fabric delivery from compute; knee is $0.9412 \cdot \min(64 f_{\text{fab}}, B)/f_{\text{eng}}\text{ MAC/cycle}$.
  * **II Impact:** Effective throughput scales as $K/\text{II}$; $\text{II}>1$ wastes fabric width unless $K_{\text{compute}}/\text{II} \ge 0.9412 B/f_{\text{eng}}$.

**2. Structural Remedy & Area-Timing**
* **Remedy:** Offline-repack Q8_0 blocks into 128b-aligned scale+qs tiles to eliminate dynamic packed-byte count $\rightarrow$ byte-buffer muxing ($-2.608\text{ ns}$, 84.5% route). Add register slices before BRAM inputs to fix the clock-independent $-0.083\text{ ns}$ hold violation, shifting MACs from LUTs ($17.2\text{k}$ vs 8 DSPs) onto DSP48E2s.
* **True Area-Timing Condition:** Full 4-HP + AXI + full FFN (gate+up+down) must close $\text{WNS}\ge 0, \text{WHS}\ge 0$ in full-chip P&R (208.7 MHz head-only closure and partial OOC do not transfer) without LUT congestion degrading routing delay.
* **Decode vs. Prefill:** Batch-1 decode ($61.7\text{ ms}$/tok at 16.21 tok/s) is strictly DDR-bound; $N$-token prefill ($87.8\text{ ms}$ E2E at 11.38 tok/s) reuses weights $N\times$, shifting the bottleneck to compute roof and II.

**3. Falsifiable Recommendation & Counterexample**
* **Recommendation:** Keep compute at a hold-fixed $125\text{ MHz}$ with offline 128b tile repacking + DSP MACs, and measure current CPU FFN latency + standalone 4-HP DMA FFN read BW *before* pursuing 200 MHz. **Falsified if:** 4-HP sustained DDR BW $>8.0\text{ GB/s}$ *and* current CPU all-FFN exceeds $75.20\text{ MB}/B$ by $>2\text{ ms}$.
* **Counterexample:** Pushing 4-engine RTL to 200 MHz while 4-HP DDR saturates at $7.5\text{ GB/s}$ (or CPU FFN is already $\le 11\text{ ms}$ in the current build) expends LUT/routing budget for $0\text{ ms}$ decode gain over 125 MHz ($75.20\text{ MB}/7.5\text{ GB/s} = 10.03\text{ ms}$ floor either way) and can regress E2E latency via PS-PL launch/quantization overhead. Verify useful speed strictly via current-build A/B wall-clock decode/prefill $\Delta\text{ms}$ on identical prompts.
