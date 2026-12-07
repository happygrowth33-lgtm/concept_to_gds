#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=${BUILD:?set BUILD to an isolated absolute output directory}
case "$out" in
    /*) ;;
    *) echo "BUILD must be absolute" >&2; exit 2 ;;
esac
python3 "$here/prepare_system.py" "$1" "$out"
verilator --binary --timing -j 2 --Mdir "$out/obj" --top-module gemma_decoder_kv260_tb \
  -Wno-fatal -f "$out/sources.f" "$here/tb/gemma_decoder_kv260_tb.sv" > "$out/compile.log" 2>&1
cd "$out"
obj/Vgemma_decoder_kv260_tb | tee control.log
