# R2 dual-clock resident stage boundary

DT-R2-1 builds four independent input archives directly from the pinned scalar R2 board freeze. Include 169 observed scalar interface signals, verified sizes/directions and every HP read/write sideband, plus the two dual-clock output ports. Both the generator and the offline check reject swapped and tampered candidate inputs.

DT-R2-2 preserves the original Tier1/Tier2 arithmetic, memories and ROM at each frequency. CSR and local service use the 125 MHz system clock. Head and four HP fabrics use the second clock and its reset. Establish source, object-graph, clock connectivity and hierarchy evidence, and identify what a real dual-clock Vivado build still needs to establish.

DT-R2-3 creates distinct candidate names, deterministic SHA manifests and reproducible tar bytes for each tier and clock. Preserve the original R38/R40 reproduction entry points and existing evidence.
