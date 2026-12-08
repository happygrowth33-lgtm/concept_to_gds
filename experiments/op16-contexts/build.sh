#!/usr/bin/env bash
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
d=$(cd "$here/../../designs" && pwd -P)
o=$1
[[ $o == /* && ! -e $o ]] || exit 2
mkdir "$o"
hf=$d/gemma_q8_exact/rtl/hardfloat
verilator --cc --exe --build -j 1 --threads 1 -O2 -CFLAGS '-O1 -std=c++17' -Wno-fatal --Mdir "$o/obj" --top-module op16_pair \
    -I"$hf" "$hf"/*.v "$d/gemma_fused_ffn/rtl/pfl_fused_input.v" "$d/kv260_live_prefill/rtl/kv_hp_reader.v" \
    "$d/gemma_resident_head/rtl/gemma_body_writer.sv" "$here"/*.sv "$here/bench.cpp" >"$o/build.log" 2>&1
