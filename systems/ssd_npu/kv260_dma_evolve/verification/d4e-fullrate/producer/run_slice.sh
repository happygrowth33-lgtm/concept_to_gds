#!/bin/bash
# usage: run_slice.sh <work dir with *-tree> <variant> <clock> <rate> ...   (one low-priority process at a time)
# Real 4,096-row workload (scope matrix: op14 over 4,096 rows, then the native op16/op17 fixtures).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); W=$1; v=$2; shift 2
E=$here/../../../kv260-gemma-dma-evolve
PROJ=$E/full-runtime-data/segments/projections.bin; FIX=$E/ffn4-exact-run/fixtures; HEAD=$E/full-runtime-data/segments/head.bin
mkdir -p "$here/results/$v"
while [ $# -ge 2 ]; do
  clock=$1; rate=$2; shift 2
  (cd "$W/$v-tree" && nice -n 20 python3 designs/gemma_decoder/dual_head/tb/absolute_sweep.py "$W/$v-run" "$PROJ" "$FIX" "$HEAD" \
     --profile one --rows 4096 --clock $clock --rates $rate --scope matrix) 2>&1 | tail -2 | cut -c1-300
  n=$clock-4096-$rate-matrix
  cp "$W/$v-run/$n.json" "$here/results/$v/" ; tail -c 20000 "$W/$v-run/$n.log" > "$here/results/$v/$n.log.tail"
done
cp "$W/$v-tree/TREE-SHA256" "$W/$v-tree/R39-COMMIT" "$here/results/$v/"
