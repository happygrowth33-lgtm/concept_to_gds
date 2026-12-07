#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
move="$here/../gemma_tensor_move/rtl"
vector="$here/../gemma_vector_ops/rtl"
out=${BUILD:?set BUILD to an isolated absolute output directory}
case "$out" in
    /*) ;;
    *) echo "BUILD must be absolute" >&2; exit 2 ;;
esac
python3 "$here/compile_program.py" "$1" "$out" "${@:3}"
python3 "$here/tb/control_fixture.py" "$out/deck.json" "$out/expected.hex"
python3 "$here/tb/embed_fixture.py" "$2" "$1" "$out"
iverilog -g2012 -s gemma_decoder_tb -P"gemma_decoder_tb.LONG_CONTEXT=${LONG_CONTEXT:-0}" \
    -I"$out" -o "$out/control.vvp" "$here/rtl/gemma_decoder.v" "$here/tb/gemma_decoder_tb.sv"
iverilog -g2012 -s gemma_decoder_system_tb -I"$out" -I"$move" -I"$vector/hardfloat" \
    -o "$out/prefix.vvp" "$here"/rtl/*.v "$here"/rtl/*.sv "$move"/*.sv \
    "$vector"/*.sv "$vector"/hardfloat/*.v "$here/tb/gemma_decoder_system_tb.sv"
cd "$out"
vvp control.vvp | tee control.log
vvp prefix.vvp | tee prefix.log
