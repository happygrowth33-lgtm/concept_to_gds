#!/usr/bin/env bash
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
d=$(cd "$here/../../designs" && pwd -P)
bench=$(cd "${2:-$here/../op17-pair}" && pwd -P)
o=$1
[[ $o == /* && ! -e $o ]] || exit 2
mkdir "$o"
cp "$d/gemma_fused_ffn/rtl/gelu_groups.hex" "$d/gemma_fused_ffn/rtl/gelu_shapes.hex" "$o"
hf=$d/gemma_q8_exact/rtl/hardfloat
ff=$d/gemma_fused_ffn/rtl
res=$d/gemma_resident_head/rtl
nice -n 15 verilator --cc --exe --build -j 1 --threads 1 -O2 -CFLAGS '-O1 -std=c++17' -Wno-fatal --Mdir "$o/obj" --top-module op17_pair \
    -I"$hf" -I"$ff" "$hf"/*.v "$ff/pfl_fused_input.v" "$ff/ffn_div.sv" \
    "$ff/ffn_gelu_compact.sv" "$ff/gemma_ffn_bridge.sv" "$d/kv260_live_prefill/rtl/kv_hp_reader.v" \
    "$res/gemma_ffn_pairs.sv" "$res/gemma_body_writer.sv" "$here/../op16-contexts/op16_context_dot.sv" \
    "$here/op17_context_lane.sv" "$here/op17_pair.sv" "$bench/bench.cpp" >"$o/build.log" 2>&1
