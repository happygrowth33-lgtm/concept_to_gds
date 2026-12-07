#!/bin/bash
# Build the resident four-port endpoint and replay op17/op16 cases.
# usage: BUILD=/abs/new/dir tb/ffn_replay.sh ARENA FIXTURES
set -euo pipefail
cd "$(dirname "$0")/.."
out=${BUILD:?fresh absolute build directory}; case "$out" in /*) ;; *) exit 2;; esac
arena=${1:?packed projections.bin}; fixture=${2:?fixtures from ffn_fixtures.py}
mkdir "$out"
here=$PWD; hf=$here/../gemma_q8_exact/rtl/hardfloat; fused=$here/../gemma_fused_ffn/rtl
cp "$fused"/gelu_groups.hex "$fused"/gelu_shapes.hex "$out"
verilator --cc --exe --build -j 3 -O3 -CFLAGS '-O3 -std=c++17' -Wno-fatal --Mdir "$out/obj" \
    --top-module gemma_resident_head -GBODY_PORTS=4 -I"$hf" -I"$fused" \
    "$hf"/*.v "$here"/../gemma_q8_exact/rtl/gemma_q8_exact.sv \
    "$fused"/pfl_fused_input.v "$fused"/ffn_div.sv "$fused"/ffn_gelu_compact.sv "$fused"/gemma_ffn_bridge.sv \
    "$here"/../kv260_live_prefill/rtl/kv_hp_reader.v \
    "$here"/rtl/*.sv "$here"/tb/ffn.cpp >"$out/compile.log" 2>&1
cd "$out"
for mode in normal stalls; do
    obj/Vgemma_resident_head "$arena" "$fixture" "$mode" >"$mode.csv"
done
# A single flipped weight bit in each stream must be caught at its own boundary.
for stream in 0 1 2; do
    if FLIP_WEIGHT_STREAM=$stream obj/Vgemma_resident_head "$arena" "$fixture" normal L10-decode \
        >"mutation-$stream.csv" 2>"mutation-$stream.err"; then
        echo "weight mutation in stream $stream was not detected" >&2; exit 1
    fi
done
grep -h . mutation-*.err >mutations.log
