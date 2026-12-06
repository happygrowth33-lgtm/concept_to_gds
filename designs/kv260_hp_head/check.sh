#!/usr/bin/env bash
set -euo pipefail
build=$1
mkdir -p "$build"
cd "$(dirname "$0")"
iverilog -g2012 -s kv260_hp_head_tb -o "$build/sim.vvp" rtl/*.v tb/kv260_hp_head_tb.v
vvp "$build/sim.vvp" | tee "$build/sim.log"
yosys -Q -q -s formal/control.ys -l "$build/formal.log"
yosys -Q -q -l "$build/synth.log" -p 'read_verilog rtl/*.v; synth_xilinx -family xcup -top kv260_hp_bench -noiopad -noclkbuf; check -assert; stat'
