#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 || $1 != /* ]]; then
    printf 'Usage: %s /absolute/new-run-dir gemma-activations.json [asic-build-dir]\n' "$0" >&2
    exit 2
fi

run=$1
trace=$2
asic=${3:-}
platform=$(cd "$(dirname "$0")" && pwd)
subsystem=$(cd "$platform/../.." && pwd)
attention=$(cd "$subsystem/../kv_attention" && pwd)
rtl=("$platform/kv_npu_kv260.v" "$subsystem"/rtl/*.v "$attention/rtl/kv_attention.v")

mkdir "$run"
cp "$trace" "$run/gemma-activations.json"
shasum -a 256 "${rtl[@]}" "$platform"/{check_replay.sh,kv_npu_kv260_tb.v,vectors.py,q8_vectors.py} \
    "$subsystem/model.py" "$attention/model.py" "$run/gemma-activations.json" > "$run/inputs.sha256"
python3 "$platform/vectors.py" "$run/gemma-activations.json" > "$run/vectors.txt"
iverilog -g2012 -s kv_npu_kv260_tb -o "$run/rtl.vvp" "${rtl[@]}" "$platform/kv_npu_kv260_tb.v"
vvp "$run/rtl.vvp" "+vectors=$run/vectors.txt" | tee "$run/rtl.log"

python3 "$platform/q8_vectors.py" > "$run/q8-vectors.txt"
vvp "$run/rtl.vvp" "+vectors=$run/q8-vectors.txt" | tee "$run/q8-rtl.log"

if [[ -n $asic ]]; then
    shasum -a 256 -c "$asic/inputs.sha256" "$asic/artifacts.sha256" > "$run/asic-manifest.log"
    iverilog -g2012 -s kv_npu_kv260_tb -o "$run/mapped.vvp" \
        "$asic/verify/kv_npu_sram/functional-cells.v" \
        "$asic/results/nangate45/kv_npu_sram/base/6_final.v" \
        "$platform/kv_npu_kv260.v" "$platform/kv_npu_kv260_tb.v"
    vvp "$run/mapped.vvp" "+vectors=$run/vectors.txt" | tee "$run/mapped.log"
    diff -u "$run/rtl.log" "$run/mapped.log"
fi
shasum -a 256 -c "$run/inputs.sha256" > "$run/inputs-check.log"
