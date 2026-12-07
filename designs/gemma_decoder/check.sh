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
python3 "$here/prepare_gqa.py" "$out/gqa"
verilator --binary --timing -j 2 --Mdir "$out/obj" --top-module gemma_decoder_system_tb \
    -Wno-fatal -DGQA_FOLDED_EXP -DGQA_OUTPUT_LOOKAHEAD \
    -I"$out" -I"$move" -I"$vector/hardfloat" -I"$out/gqa" \
    "$here"/rtl/*.v "$here"/rtl/*.sv "$move"/*.sv "$vector"/*.sv "$vector"/hardfloat/*.v \
    "$out"/gqa/*.v "$out"/gqa/*.sv "$here"/../gemma_attention_endpoint/rtl/*.sv \
    "$here"/../gemma_format_endpoint/rtl/*.sv "$here/tb/gemma_decoder_system_tb.sv" > "$out/compile.log" 2>&1
cd "$out"
vvp control.vvp | tee control.log
obj/Vgemma_decoder_system_tb | tee prefix.log
