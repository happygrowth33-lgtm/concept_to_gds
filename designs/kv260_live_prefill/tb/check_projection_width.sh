#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=${BUILD:?set BUILD to an isolated absolute output directory}
case "$out" in
    /*) ;;
    *) echo "BUILD must be absolute" >&2; exit 2 ;;
esac
mkdir "$out"
python3 "$here/projection_width_fixture.py" "$1" "$2" "$3" "$out/vectors" "${@:4}"
iverilog -g2012 -s pfl_projection_width_tb -o "$out/sim.vvp" "$here"/../rtl/*.v "$here/pfl_projection_width_tb.sv"
vvp "$out/sim.vvp" "+vectors=$out/vectors" | tee "$out/mixed.log"
