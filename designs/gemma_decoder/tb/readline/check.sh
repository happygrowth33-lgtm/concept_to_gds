#!/usr/bin/env bash
# Use a new absolute BUILD and the directory holding the frozen deck.vh and deck.hex.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
designs=$(cd "$here/../../.." && pwd)
native=$(cd "$1" && pwd)
out=${BUILD:?supply a new absolute BUILD directory}
[[ $out == /* && ! -e $out ]] || exit 2
mkdir -p "$out"
iverilog -g2012 -s transport_tb -o "$out/unit.vvp" "$designs/gemma_tensor_move/rtl/gemma_tensor_axi.sv" "$here/transport_tb.sv"
vvp "$out/unit.vvp" | tee "$out/unit.log"
iverilog -g2012 -I "$native" -s ranges_tb -o "$out/ranges.vvp" "$designs/gemma_decoder/rtl/gemma_decoder.v" "$here/ranges_tb.sv"
(cd "$native" && vvp "$out/ranges.vvp") | tee "$out/ranges.log"
python3 "$here/mutations.py" "$out/mutations" "$native"
cd "$here"
for task in bmc coherence cover; do
    sby -d "$out/$task" transport.sby "$task"
done
