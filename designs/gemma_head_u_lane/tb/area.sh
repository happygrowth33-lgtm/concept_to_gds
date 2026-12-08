#!/bin/bash
# Generic Yosys mapping (synth_xilinx, xcup) of the U lane and the baseline lane. Not Vivado.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"; d="$here/../.."; out="${1:-$here/../../../../head-u-lane-run}"
hf="$d/gemma_q8_exact/rtl/hardfloat"
hfsrc="$hf/HardFloat_primitives.v $hf/HardFloat_rawFN.v $hf/HardFloat_specialize.v $hf/addRecFN.v $hf/fNToRecFN.v $hf/iNToRecFN.v $hf/isSigNaNRecFN.v $hf/mulRecFN.v $hf/recFNToFN.v $hf/recFNToRecFN.v"
one() { yosys -q -l "$out/yosys-$1.log" -p "verilog_defaults -add -I$hf; read_verilog -sv $2 $d/gemma_q8_exact/rtl/gemma_q8_exact.sv $hfsrc; synth_xilinx -family xcup -top $1 -flatten; tee -o $out/stat-$1.txt stat" > /dev/null 2>&1
        tail -c 30000 "$out/yosys-$1.log" > "$out/yosys-$1.tail"; rm "$out/yosys-$1.log"; }
one gemma_head_u_lane "$here/../rtl/gemma_head_u_lane.sv $here/../rtl/gemma_nibble_input.v"
one gemma_head_lane "$d/gemma_resident_head/rtl/gemma_head_lane.sv $d/gemma_fused_ffn/rtl/pfl_fused_input.v"
