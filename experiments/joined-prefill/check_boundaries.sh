#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(cd "$here/../.." && pwd -P)
stage=$(cd "$1" && pwd -P)
out=$2
[[ "$out" == /* && ! -e "$out" ]] || exit 2
mkdir "$out"
run_case(){
    local top=$1
    shift
    iverilog -g2012 -s "$top" -I"$stage/include" -I"$root/designs/gemma_tensor_move/rtl" -o "$out/$top" "$@" "$here/$top.sv"
    (cd "$stage/memory" && nice -n 18 vvp "$out/$top") | tee "$out/$top.log"
}
run_case kv_tb "$root/designs/gemma_decoder/rtl/gemma_pair_kv.sv"
run_case rewind_tb "$root/designs/gemma_tensor_move/rtl/gemma_tensor_move.sv"
run_case publication_tb "$root/designs/gemma_decoder/rtl/gemma_decoder.v"
