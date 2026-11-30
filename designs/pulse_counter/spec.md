# Pulse counter specification

The block counts enabled rising clock edges and exposes the current count as an
unsigned 8-bit value.

| ID | Requirement |
| --- | --- |
| PC-1 | On each rising edge of `clk`, an asserted active-high `reset` sets `count` to zero, even when `enable` is asserted. |
| PC-2 | With reset deasserted and `enable` asserted, increment the previous count modulo 256. |
| PC-3 | With reset and enable both deasserted, preserve the previous count. |
| PC-4 | Before the first sampled reset, the output is unspecified. |
| PC-5 | Use a 10 ns target clock and 1 ns input and output delays in the example implementation. |

The microarchitecture is one state register with a synchronous reset and an
enabled increment path. The Python reference model generates directed and
seeded-random input and expected-output vectors from PC-1 through PC-4. Formal
properties check the three transition rules for arbitrary input sequences.

| Requirement | Evidence |
| --- | --- |
| PC-1 | Directed reset with enable high and inductive reset assertion |
| PC-2 | Directed 257-cycle run including wraparound and inductive increment assertion |
| PC-3 | Directed hold cycles and inductive hold assertion |
| PC-4 | Simulation begins with a sampled reset. Formal starts with unconstrained counter state. |
| PC-5 | SDC inputs and post-route setup and hold metrics |
