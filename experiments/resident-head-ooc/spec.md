# Resident head timing characterization

| ID | Fixed experiment contract |
| --- | --- |
| HEAD-OOC-1 | Use every compiled source, header and initialization file from the canonical img03 archive. Elaborate the shared resident head used by opcodes 14, 16 and 17 with 262144 vocabulary rows, four body ports, four lane/reader instances, the body writer and FFN pairs/compact GELU. Preserve the unused diagnostic output connections of the parent decoder. |
| HEAD-OOC-2 | Register external synchronous inputs and outputs on the head clock. Keep debug outputs disconnected. Reset is a registered synchronous data input. Use BUFGCE_X0Y76 as the OOC clock source, 0.500 ns maximum and 0.000 ns minimum I/O delays. Elaboration adds one launch and one capture stage only at the measurement boundary. |
| HEAD-OOC-3 | Run Vivado 2022.2 OOC on XCK26-SFVC784-2LV-C. Independently synthesize, optimize, place, physically optimize and route 8.000, 6.000 and 5.000 ns targets, in that order, with single-worker settings, default directives and three new directories. Use the same inputs and constraints apart from period. |
| HEAD-OOC-4 | Report route completeness, DRC, coverage, whole-wrapper and head-only LUT/DSP/BRAM/URAM use, setup/hold endpoints for boundary and head path groups, and pulse width. A timing result requires routed nets, zero routing errors, complete timing coverage, no blocking DRC and finite slack. Scope is the isolated synchronous head. Whole-chip routing, CDC, power, firmware, board delivery rate and system frequency require separate evidence. |

The experimental clock source and external delays follow the established registered KV260 OOC harness. Its old deck routed once and re-timed the resulting netlist. The three independent implementations here allow the tools to optimize for each requested period. No per-period tuning or retrospective clock changes are part of this sweep.
