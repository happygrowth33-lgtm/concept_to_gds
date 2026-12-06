# KV260 four-engine projection timing comparison

PHY-01. Compare the same four-lane projection interface on XCK26-sfvc784-2LV-c. The primary timing target is 125 MHz. Sweep the frozen routes at approximate 150, 175 and 200 MHz. Preserve placement and route checkpoints.

PHY-02. The out-of-context experiment represents same-clock on-chip producers and consumers. The clock is the only top-level port. Shift registers launch every request/data signal and register every result. A 32-bit PRBS drives scan controls and incorporates the observed output. The harness exists for timing analysis. Functional stimulus is exercised independently by the operator owners.

PHY-03. Evaluate worst setup, hold, pulse width, coverage, routing errors and resources. Report the entire registered design and internal operator subset. Require zero unconstrained internal endpoints. Preserve failing variants and report the exact physical optimization stage. IO PHY, PS DDR, AXI controller, system clocks and FPGA board measurements are outside this boundary.

## Recorded outcome

Vivado 2022.2 completed seven serial implementation runs on XCK26-sfvc784-2LV-c. Every target passed setup, hold and pulse-width checks. All routable nets completed with no routing errors and each timing coverage report shows zero unconstrained internal endpoints. Every implementation target has its own checked report and checkpoint digest in [evidence](evidence).

| Variant | Implementation target (MHz) | Worst setup / hold (ns) | Operator LUT | Operator FF | RAMB36 | DSP | Setup at 200 MHz on this route (ns) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Four-engine baseline | 125 | +2.138 / +0.010 | 17,181 | 9,364 | 0 | 8 | −0.862 |
| Fixed-slice gearbox, initial | 125 | +2.447 / +0.010 | 17,014 | 9,002 | 0 | 8 | −0.553 |
| Fixed-slice gearbox, guarded | 125 | +2.623 / +0.010 | 16,762 | 8,958 | 0 | 8 | −0.377 |
| FIX1 with staged activation storage | 125 | +2.727 / +0.009 | 14,915 | 11,540 | 0 | 8 | −0.273 |
| FIX1 combined with fixed-slice gearbox | 125 | +2.284 / +0.010 | 16,571 | 10,248 | 0 | 8 | −0.716 |
| FIX1 with staged activation storage | 200 | +0.380 / +0.010 | 14,935 | 11,540 | 0 | 8 | +0.380 |
| Weight-stationary prefill, batch 8, four parallel token lanes | 125 | +2.010 / +0.010 | 13,530 | 5,958 | 20 | 8 | −0.990 |

Timing covers the registered wrapper and operator. Area is reported for the operator instance. The same source can yield different physical results when synthesis and placement use a different target clock. FIX1 was selected for a fresh 200 MHz implementation from the two functionally qualified scalar candidates available at selection time. The 125 MHz route for the guarded gearbox completed later. At 200 MHz the selected implementation routed all 26,098 nets and had positive slack at all 28,981 setup and hold endpoints. The eight DSP pipeline advisories remain in its DRC report.

The baseline and initial fixed-slice gearbox accepted an extra input beat on contiguous commands in independent functional tests. The guarded, FIX1 and combined revisions passed this check. The prefill operator broadcasts weights from one input stream across prompt positions. Each scalar operator has four independent weight streams. Their useful work and memory interfaces differ.

All seven runs are out-of-context FPGA characterizations. The campaign measured 3,781.2 seconds of serial job time. Full-chip interconnect timing, workload switching power, board performance and end-to-end token rate remain separate acceptance measurements.
