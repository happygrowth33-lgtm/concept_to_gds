#!/bin/sh
set -eu
stage=$(cd "$1" && pwd)
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=$2
mkdir "$out"
(cd "$stage" && shasum -a 256 -c SHA256SUMS > /dev/null)
manifest=$(shasum -a 256 "$stage/SHA256SUMS" | cut -c 1-64)
test "$manifest" = 2fe058cf996587e5dedb6f059fa1a9baf79c22433a06452720376e83d0150dac
iverilog -g2012 -s line_boundary_tb -I "$stage/include" -o "$out/test.vvp" \
  "$stage/rtl/000_gemma_decoder.v" "$stage/rtl/008_gemma_tensor_axi.sv" "$here/line_boundary_tb.sv"
cp "$stage/memory/deck.hex" "$out/deck.hex"
cd "$out"
for suffix in 00 10 20 30 40 50 60 70 80 90 a0 b0 c0 d0 e0 f0; do
    vvp test.vvp "+base=200000$suffix" > "case-$suffix.log"
    case "$suffix" in
        00|10) grep -E '^(BOUND|PASS)' "case-$suffix.log";;
        *) grep '^PASS' "case-$suffix.log";;
    esac
done
