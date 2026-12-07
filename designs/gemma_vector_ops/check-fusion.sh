#!/usr/bin/env bash
# VEC-04 contraction evidence. Simulation only: no board, no Vivado.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=${BUILD:?set BUILD to an isolated absolute output directory}
base=${BASE:-d2d2de6}
case "$out" in /*) ;; *) echo "BUILD must be absolute" >&2; exit 2 ;; esac
mkdir "$out"
attention="$here/../gemma_gqa_attention/rtl/parallel"
python3 "$here/tb/fusion_vectors.py" "$out" | tee "$out/result.txt"
# The engine before the contraction change, renamed so both can be simulated together.
git -C "$here" show "$base:designs/gemma_vector_ops/rtl/gemma_vector_ops.sv" |
    sed 's/^module gemma_vector_ops(/module gemma_vector_ops_base(/' > "$out/gemma_vector_ops_base.sv"
grep -q '^module gemma_vector_ops_base(' "$out/gemma_vector_ops_base.sv"
git -C "$here" diff --quiet "$base" -- "$attention" "$here/../gemma_attention_endpoint"
echo "attention RTL identical to $base" | tee -a "$out/result.txt"
hf="$here/rtl/hardfloat"
cd "$out"
for mode in 0 1; do
    iverilog -g2012 -s rope_fusion_tb -Prope_fusion_tb.BASE=$mode -I"$out" -I"$hf" -o rope$mode.vvp \
        "$here/rtl/gemma_vector_ops.sv" "$out/gemma_vector_ops_base.sv" "$hf"/*.v "$here/tb/rope_fusion_tb.sv"
    vvp -n rope$mode.vvp | tee -a result.txt
done
iverilog -g2012 -s vector_lockstep_tb -I"$hf" -o lockstep.vvp \
    "$here/rtl/gemma_vector_ops.sv" "$out/gemma_vector_ops_base.sv" "$hf"/*.v "$here/tb/vector_lockstep_tb.sv"
vvp -n lockstep.vvp | tee -a result.txt
iverilog -g2012 -s gqa_denominator_tb -I"$out" -I"$attention" -I"$hf" -o denominator.vvp \
    "$attention/gqa_fp.sv" "$attention/gqa_lane.sv" "$attention/hardfloat/mulAddRecFN.v" \
    "$hf"/HardFloat_primitives.v "$hf"/HardFloat_rawFN.v "$hf"/HardFloat_specialize.v "$hf"/addRecFN.v \
    "$hf"/mulRecFN.v "$hf"/fNToRecFN.v "$hf"/recFNToFN.v "$hf"/recFNToRecFN.v "$hf"/isSigNaNRecFN.v \
    "$here/tb/gqa_denominator_tb.sv"
vvp -n denominator.vvp | tee -a result.txt
if grep -q FAIL result.txt || [ "$(grep -c '^PASS' result.txt)" != 4 ]; then
    echo "fusion check failed" >&2; exit 1
fi
echo "fusion check passed"
