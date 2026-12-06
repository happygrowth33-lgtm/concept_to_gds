# First offline restart

Vivado 2022.2 validated the four AXI4 HP ports and instantiated the block design. During synthesis, parent and helper processes reached an aggregate reported peak virtual size of 11,883.859 MB. The guest kernel killed Vivado and the execution wrapper returned 137. There is no routed checkpoint, timing result or bitstream for this attempt.

The build staged commit `bceba50eb274c3625aa6436fd03ea8317056fa2a` from the integration branch. Its nine implementation-file digests match the previous interrupted run. The second offline restart used a separate build directory and an additional temporary 6 GiB of swap in the guest. It carried the same RTL and Tcl sources.
