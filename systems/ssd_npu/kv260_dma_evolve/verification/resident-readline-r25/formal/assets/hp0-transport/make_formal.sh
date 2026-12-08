#!/bin/bash
# Formal copies of the original RTL.
#  gemma_tensor_axi_formal.sv : original text + one include line before `endmodule` (128-bit data).
#  gemma_tensor_axi_narrow.sv : the same with every [127:0] replaced by [3:0], for deep bounded and
#                               cover runs. The control logic never examines data bits, so the control
#                               behavior is the same; the full-width file is the one proved by induction.
set -eu
cd "$(dirname "$0")"
awk '/^endmodule/ { print "`include \"props.vh\"" } { print }' orig/gemma_tensor_axi.sv > formal/gemma_tensor_axi_formal.sv
{ echo '`define FW 4'; sed 's/\[127:0\]/[3:0]/g' formal/gemma_tensor_axi_formal.sv; } > formal/gemma_tensor_axi_narrow.sv
diff orig/gemma_tensor_axi.sv formal/gemma_tensor_axi_formal.sv > formal/formal-copy.diff || true
