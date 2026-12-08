#!/bin/sh
set -eu
if [ "$#" != 3 ]; then echo "usage: run.sh ARCHIVED_DECODE_LOCAL_CSV[.gz] ARCHIVED_AXI_CSV[.gz] NEW_OUTPUT" >&2; exit 2; fi
here=$(cd "$(dirname "$0")" && pwd)
dual=$(cd "$here/../.." && pwd)
designs=$(cd "$dual/../.." && pwd)
mkdir "$3"
out=$(cd "$3" && pwd)
python3 "$here/extract.py" "$1" "$out"
for flavor in plain nba; do
 case "$flavor" in plain) defines=""; cases="0:0 1:0 1:1 1:731 1:2499 1:-1";; nba) defines=-DNBA_CLOCKS; cases="1:0";; esac
 iverilog -g2012 $defines -s bench -o "$out/$flavor.vvp" "$here/bench.sv" \
   "$designs/gemma_tensor_move/rtl/gemma_tensor_axi.sv" "$dual/gemma_hp_lane_cdc.sv" "$dual/gemma_clock_fifo.sv"
 for spec in $cases; do
  mode=${spec%:*}; phase=${spec#*:}
  target="$out/$flavor-$mode-$phase"
  mkdir "$target"
  ln -s ../demands.txt ../read.hex "$target/"
  (cd "$target" && vvp "../$flavor.vvp" "+dual=$mode" "+phase=$phase" >simulation.log)
 done
done
# Change the requested word of the first 16-beat miss, preserving framing.
mkdir "$out/mutated"
ln -s ../demands.txt "$out/mutated/"
python3 - "$out" <<'PYTEST'
from pathlib import Path
import sys
out=Path(sys.argv[1])
lines=(out/"read.hex").read_text().splitlines()
idx=(int((out/"demands.txt").read_text().splitlines()[0].split()[3],16)>>4)&15
lines[idx]=f"{int(lines[idx],16)^1:032x}"
(out/"mutated/read.hex").write_text("\n".join(lines)+"\n")
PYTEST
code=0
(cd "$out/mutated" && vvp ../plain.vvp +dual=1 +phase=731 >simulation.log) || code=$?
echo "$code" >"$out/mutated/return-code"
python3 "$here/score.py" "$out" "$2" >"$out/result.json"
