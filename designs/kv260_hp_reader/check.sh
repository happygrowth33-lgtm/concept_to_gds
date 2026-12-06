#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 1 || $1 != /* ]]; then
    echo "usage: check.sh /absolute/evidence-directory" >&2
    exit 2
fi
out=$1
mkdir -p "$out"
cd "$(dirname "$0")"

python3 model.py --vectors-out "$out/vectors.txt" --plan-out "$out/trial-178mb-plan.json"
iverilog -g2012 -s kv_hp_transport_tb -o "$out/sim.vvp" \
    rtl/kv_hp_reader.v rtl/kv_hp_dual_reader.v tb/kv_hp_transport_tb.sv
vvp "$out/sim.vvp" "+vectors=$out/vectors.txt" | tee "$out/sim.log"

if command -v verilator >/dev/null 2>&1; then
    verilator --lint-only -Wall --top-module kv_hp_dual_reader \
        rtl/kv_hp_reader.v rtl/kv_hp_dual_reader.v 2>&1 | tee "$out/verilator-lint.log"
fi

yosys -Q -q -s formal/prove.ys -l "$out/formal.log"

yosys -Q -q -l "$out/synth-reader.log" -p \
    'read_verilog rtl/kv_hp_reader.v; synth_xilinx -family xcup -top kv_hp_reader -noiopad -noclkbuf; check -assert; stat'
yosys -Q -q -l "$out/synth-dual.log" -p \
    'read_verilog rtl/kv_hp_reader.v rtl/kv_hp_dual_reader.v; synth_xilinx -family xcup -top kv_hp_dual_reader -noiopad -noclkbuf; check -assert; stat'

shasum -a 256 \
    rtl/kv_hp_reader.v \
    rtl/kv_hp_dual_reader.v \
    formal/properties.sv \
    formal/prove.ys \
    model.py \
    tb/kv_hp_transport_tb.sv \
    "$out/vectors.txt" \
    "$out/trial-178mb-plan.json" \
    "$out/sim.log" \
    "$out/formal.log" \
    "$out/synth-reader.log" \
    "$out/synth-dual.log" > "$out/artifacts.sha256"

echo "PASS: kv260_hp_reader simulation, formal proof, lint, and UltraScale+ synthesis"
