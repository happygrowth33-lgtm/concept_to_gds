#!/usr/bin/env bash
set -euo pipefail
build=$1
mkdir -p "$build"
cd "$(dirname "$0")"
args=()
if [[ -n ${KHH2_MODEL:-} || -n ${KHH2_CAPTURE_DIR:-} ]]; then
    : "${KHH2_MODEL:?expected path to pinned Gemma GGUF}"
    : "${KHH2_CAPTURE_DIR:?expected path to measured.json and q8-cases.json}"
    vectors=$(mktemp -d "$build/capture.XXXXXX")/vectors.txt
    python3 model.py "$KHH2_MODEL" "$KHH2_CAPTURE_DIR" "$vectors"
    args=("+fixture=$vectors")
fi
iverilog -g2012 -s kv260_hp_head4_tb -o "$build/sim.vvp" rtl/*.v tb/kv260_hp_head4_tb.v
vvp "$build/sim.vvp" ${args[@]+"${args[@]}"} | tee "$build/sim.log"
yosys -Q -q -s formal/control.ys -l "$build/formal.log"
yosys -Q -q -l "$build/synth.log" -p 'read_verilog rtl/*.v; synth_xilinx -family xcup -top kv260_hp_bench -noiopad -noclkbuf; check -assert; stat'
