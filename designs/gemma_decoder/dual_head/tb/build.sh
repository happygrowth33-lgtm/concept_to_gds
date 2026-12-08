#!/usr/bin/env bash
set -euo pipefail
tb=$(cd "$(dirname "$0")" && pwd)
dual=$(dirname "$tb")
designs=$(cd "$dual/../.." && pwd)
out=${1:?fresh absolute build path}
mode=${2:?single or dual}
[[ $out == /* && ( $mode == dual || $mode == single ) ]]
mkdir "$out"
python3 "$tb/make_cut.py" "$out/head_cut_test.sv" "${3:-8}"
define=+define+GEMMA_SINGLE_HEAD_TEST
[[ $mode == single ]] || define=+define+GEMMA_DUAL_HEAD
hf="$designs/gemma_q8_exact/rtl/hardfloat"
ff="$designs/gemma_fused_ffn/rtl"
cp "$ff"/{gelu_groups,gelu_shapes}.hex "$out/"
cd "$out"
verilator --cc --exe --build -j "${RTL_BUILD_JOBS:-2}" -O2 -CFLAGS '-std=c++17 -O2' -Wno-fatal --top-module head_cut_test \
  --Mdir "$out/obj" "$define" -I"$dual" -I"$hf" -I"$ff" head_cut_test.sv "$dual"/*.sv "$dual/gemma_head_cdc_bridge.v" \
  "$hf"/*.v "$designs/gemma_q8_exact/rtl/gemma_q8_exact.sv" "$ff/pfl_fused_input.v" "$ff/ffn_div.sv" \
  "$ff/ffn_gelu_compact.sv" "$ff/gemma_ffn_bridge.sv" "$designs/kv260_live_prefill/rtl/kv_hp_reader.v" \
  "$designs"/gemma_resident_head/rtl/*.sv "$tb/test.cpp" > build.log 2>&1
