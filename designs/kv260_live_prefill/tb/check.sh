#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=${BUILD:?set BUILD to an isolated output directory}
mkdir -p "$out"
rtl=${RTL_DIR:-"$here/../rtl"}
python3 "$here/q40_fixture.py" "$out" "$@"
iverilog -g2012 -s kv260_live_prefill_tb -o "$out/sim.vvp" "$rtl"/*.v "$here/kv260_live_prefill_tb.sv"
vvp "$out/sim.vvp" "+ddr=$out/ddr.hex" "+q40=$out/q40.hex" | tee "$out/sim.log"
