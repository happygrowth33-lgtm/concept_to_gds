# Antigravity numerical-review

Provider opinion, archived for attribution. [Numerical corrections](README.md).

**Minimum Clock:** $4 \times 16\text{ B} \times 0.8 = 51.2\text{ B/cycle}$; matching $10\text{ GB/s}$ DDR requires **$195.31\text{ MHz}$** ($10\text{ GB/s} / 51.2\text{ B}$).

**Transfer-Only Limits ($W = 75,202,560\text{ B}$):**
- **125 MHz:** $6.40\text{ GB/s}$ ($11.75\text{ ms}$, **$85.10\text{ tok/s}$**)
- **200 MHz:** $10.00\text{ GB/s}$ DDR-capped ($7.52\text{ ms}$, **$132.97\text{ tok/s}$**; ports support $10.24\text{ GB/s}$)

**Prefill Reuse:** **Yes**—stationary Q8_0 weight blocks stream across token tiles, amortizing DDR reads.

**Decisive Initiative:** Add deep decoupled AXI input FIFOs/prefetch buffers to absorb stalls ($44.86 \to 60.16\text{ MAC/cycle}$) while pipelining datapaths for timing.
