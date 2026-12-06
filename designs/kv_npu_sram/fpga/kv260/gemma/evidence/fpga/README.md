# KV260 Q8 projection build

Vivado 2022.2 implemented the K26 PS/GPIO design with the original paged
attention subsystem and the Q8D1 integer dot extension. At a 10 ns PL0
period, all 4,841 routable nets were routed. Worst setup slack was +3.974 ns
and worst hold slack was +0.013 ns. The routed design used 2,246 CLB LUTs
and 2,614 flip-flops. DSP and block RAM utilization were both zero. Vivado
reported one RTSTAT-10 no-load warning on SmartConnect nets.

The RTL simulation used 98 numerical blocks plus a protocol case, and
replayed 50 cases from the existing paged-attention fixture. The Yosys
GPIO property check covers a 10-cycle bound. A separate temporal induction
attempt did not establish an unbounded proof within seven steps. These
reports cover programmable logic implementation and functional checks.
End-to-end inference throughput requires a separate timed board run.

`rtl.sha256` covers staged Verilog and Tcl. `out.sha256` identifies the
raw routed reports, bitstream and bootgen binary. `firmware.sha256` covers
the three files in the installable package. The full run directory is
`build/kv260-gemma-dot.GD8shFK3` in the primary checkout. Build commands
and the register contract are in the platform spec.
