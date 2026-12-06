# KV260 four-engine projection timing comparison

PHY-01. Compare the same four-lane projection interface on XCK26-sfvc784-2LV-c. The primary timing target is 125 MHz. Sweep the frozen routes at approximate 150, 175 and 200 MHz. Preserve placement and route checkpoints.

PHY-02. The out-of-context experiment represents same-clock on-chip producers and consumers. The clock is the only top-level port. Shift registers launch every request/data signal and register every result. A 32-bit PRBS drives scan controls and incorporates the observed output. The harness exists for timing analysis. Functional stimulus is exercised independently by the operator owners.

PHY-03. Evaluate worst setup, hold, pulse width, coverage, routing errors and resources. Report the entire registered design and internal operator subset. Require zero unconstrained internal endpoints. Preserve failing variants and report the exact physical optimization stage. IO PHY, PS DDR, AXI controller, system clocks and FPGA board measurements are outside this boundary.
