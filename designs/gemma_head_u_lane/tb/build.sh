#!/bin/bash
# Build both Verilator models into OUT (default: a run directory outside git).
set -eu
here="$(cd "$(dirname "$0")" && pwd)"; d="$here/../.."
out="${1:-$here/../../../../head-u-lane-run}"; mkdir -p "$out"
hf="$d/gemma_q8_exact/rtl/hardfloat"
common="--cc --exe -O3 --x-assign fast --x-initial fast -Wno-fatal -Wno-WIDTH -Wno-UNUSED -Wno-DECLFILENAME -Wno-PINMISSING -Wno-UNOPTFLAT -I$hf -CFLAGS -O2 -CFLAGS -ffp-contract=off -CFLAGS -std=c++17 -CFLAGS -I$here"
hfsrc="$hf/HardFloat_primitives.v $hf/HardFloat_rawFN.v $hf/HardFloat_specialize.v $hf/addRecFN.v $hf/fNToRecFN.v $hf/iNToRecFN.v $hf/isSigNaNRecFN.v $hf/mulRecFN.v $hf/recFNToFN.v $hf/recFNToRecFN.v"
verilator $common --top-module gemma_head_u_lane --Mdir "$out/obj_u" -o tb_u \
    "$here/../rtl/gemma_head_u_lane.sv" "$here/../rtl/gemma_nibble_input.v" "$d/gemma_q8_exact/rtl/gemma_q8_exact.sv" $hfsrc "$here/tb.cpp" > "$out/verilate_u.log" 2>&1
make -C "$out/obj_u" -f Vgemma_head_u_lane.mk -j4 > "$out/make_u.log" 2>&1
verilator $common -CFLAGS -DPLAIN --top-module gemma_head_lane --Mdir "$out/obj_plain" -o tb_plain \
    "$d/gemma_resident_head/rtl/gemma_head_lane.sv" "$d/gemma_fused_ffn/rtl/pfl_fused_input.v" "$d/gemma_q8_exact/rtl/gemma_q8_exact.sv" $hfsrc "$here/tb.cpp" > "$out/verilate_plain.log" 2>&1
make -C "$out/obj_plain" -f Vgemma_head_lane.mk -j4 > "$out/make_plain.log" 2>&1
echo "$out"
