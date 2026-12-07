#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
core=$(cd "$here/../../gemma_fused_ffn/rtl" && pwd)
out=${BUILD:?set BUILD to an isolated absolute output directory}
case "$out" in
    /*) ;;
    *) echo "BUILD must be absolute" >&2; exit 2 ;;
esac
mkdir "$out"
python3 "$here/fused_dma_fixture.py" "$1" "$2" "$out/vectors"
cp "$core"/gelu_{groups,shapes}.hex "$out/"
verilator --binary --timing -Wno-fatal -j 2 --Mdir "$out/obj" \
    --top-module pfl_projection_width_tb -GFUSED_PRESENT=1 -I"$core" \
    "$here"/../rtl/*.v "$core"/*.sv "$core/pfl_fused_input.v" "$here/pfl_projection_width_tb.sv" > "$out/compile.log" 2>&1
cd "$out"
obj/Vpfl_projection_width_tb "+vectors=$out/vectors" | tee sim.log
