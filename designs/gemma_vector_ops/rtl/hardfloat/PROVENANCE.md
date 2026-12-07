The RTL arithmetic modules are from Berkeley HardFloat Release 1, distributed under the 3-clause BSD license in COPYING.txt. This directory contains the recoding converters, common arithmetic, multiply/add and small iterative divide/square-root dependencies. The specialization files originate in source/RISCV; they select deterministic default NaNs. The archive SHA-256 is 6b3757c9fbfa2230c6a2b84605e39372cb589dd7500e979c4f0b8ecc8a03b14b. [Berkeley HardFloat release archive](https://www.jhauser.us/arithmetic/HardFloat-1.zip)

Two edits in divSqrtRecFN_small.v remove a redundant declaration of the output sqrtOpOut rejected by Icarus Verilog and sample the active-low clear on the rising clock edge to match the vector-engine synchronous reset contract. Other upstream files are byte-for-byte copies.

mulAddRecFN.v is the copy already used by gemma_gqa_attention, added unmodified for the fused RoPE step.
