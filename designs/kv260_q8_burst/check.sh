#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 1 || $1 != /* ]]; then
    echo "usage: check.sh /absolute/evidence-directory" >&2
    exit 2
fi
out=$1
mkdir -p "$out"
cd "$(dirname "$0")"
python3 model.py > "$out/vectors.txt"
iverilog -g2012 -s kv260_q8_burst_tb -o "$out/sim.vvp" rtl/kv260_q8_burst.v tb/kv260_q8_burst_tb.v
vvp "$out/sim.vvp" "+vectors=$out/vectors.txt" | tee "$out/sim.log"
verilator --lint-only --top-module kv260_q8_burst rtl/kv260_q8_burst.v
yosys -Q -q -s formal/prove.ys -l "$out/formal.log"
yosys -Q -q -l "$out/synth.log" -p 'read_verilog rtl/kv260_q8_burst.v; synth_xilinx -family xcup -top kv260_q8_burst -noiopad -noclkbuf; check -assert; stat'
echo 'PASS: Offline simulation, 12-cycle bounded protocol checks and standalone UltraScale+ logic synthesis'
