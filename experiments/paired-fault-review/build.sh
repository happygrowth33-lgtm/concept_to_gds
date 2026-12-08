#!/usr/bin/env bash
set -eu
src=$(cd "$1" && pwd -P)
out=$2
test "${out:0:1}" = /
test ! -e "$out"
mkdir "$out"
here=$(cd "$(dirname "$0")" && pwd -P)
d=$src/designs
hf=$d/gemma_q8_exact/rtl/hardfloat
ff=$d/gemma_fused_ffn/rtl
res=$d/gemma_resident_head/rtl
rtl=$d/gemma_decoder/rtl
files=("$hf"/*.v "$ff/pfl_fused_input.v" "$ff/ffn_div.sv" "$ff/ffn_gelu_compact.sv" "$ff/gemma_ffn_bridge.sv" "$d/kv260_live_prefill/rtl/kv_hp_reader.v" "$res/gemma_ffn_pairs.sv" "$res/gemma_body_writer.sv" "$rtl/gemma_paired_dot.sv" "$rtl/gemma_paired_lane.sv" "$rtl/gemma_paired_head.sv")
( cd "$src"; for f in "${files[@]}" "$ff/gelu_groups.hex" "$ff/gelu_shapes.hex" "$hf"/*.vi; do shasum -a 256 "${f#"$src/"}"; done ) > "$out/inputs.sha256"
cp "$ff/gelu_groups.hex" "$ff/gelu_shapes.hex" "$out"
git -C "$src" rev-parse HEAD > "$out/source-revision"
verilator --version > "$out/tool-version"
nice -n 12 verilator --cc --exe --build -j 1 --threads 1 -O1 -CFLAGS '-O1 -std=c++17' -Wno-fatal --Mdir "$out/obj" --top-module probe -I"$ff" -I"$hf" "${files[@]}" "$here/probe.sv" "$here/bench.cpp" > "$out/build.log" 2>&1
