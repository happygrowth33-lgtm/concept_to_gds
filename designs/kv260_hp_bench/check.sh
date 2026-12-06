#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 1 || $1 != /* ]]; then echo 'usage: check.sh /absolute/output' >&2; exit 2; fi
out=$1
mkdir -p "$out"
cd "$(dirname "$0")"
for row in 0 1; do
    iverilog -g2012 -s control_tb "-Pcontrol_tb.ENABLE_ROW=$row" \
        -o "$out/control$row.vvp" rtl/kv_hp_control.v tb/control_tb.v
    vvp "$out/control$row.vvp" | tee "$out/control$row.log"
done
for top in row_tb integrated_tb; do
    iverilog -g2012 -s "$top" -o "$out/$top.vvp" rtl/*.v "tb/$top.v"
    vvp "$out/$top.vvp" | tee "$out/$top.log"
done
