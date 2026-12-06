# Antigravity cross-review

Provider opinion, archived for attribution. [Numerical corrections](README.md).

**Contract Challenge:** On-board DRAM stall probability $p_s$ is unmeasured; asserting stall-free delivery violates contract—44.86 MAC/cyc must gate acceptance until board-characterized, shifting ideal 10 GB/s crossover above 156.25 MHz ($10\text{ GB/s} / ((1-p_s)\times\text{bytes/cyc})$).

**Gearbox & Skid:** Track $\text{phase} \in [0..16]$ over **accepted** (`valid && ready`) 16B beats (272B = $8\times 34\text{B}$ blocks, $\gcd(16,34)=2$). Use a 2-entry skid buffer ahead of phase-indexed barrel muxes and replicated decoders so backpressure freezes phase cleanly without combinational ready-to-valid loops.

**GCD/Tails & Timing:** If each 34B block spans 64 weights, 8 blocks = 512 weights: $640 = 512+128$ (2 tail blocks = 68B, 5 beats with 12B pad/flush); $2048 = 4\times 512$ (exact, zero tail). Verify setup/hold separately across all 17 mux phases, skid full/empty corners, and multi-corner STA.

**200 MHz & Prefill:** 200 MHz helps decode only if MAC efficiency drops (<44.86 MAC/cyc, needing >156.25 MHz to absorb $\le 10\text{ GB/s}$) or BW $>10\text{ GB/s}$. However, **prefill** ($M$ tokens) tiles weights from DRAM into BRAM/URAM and reuses each 34B block $M\times$, multiplying arithmetic intensity and making 200 MHz directly compute-bound beneficial without full weight residency.
