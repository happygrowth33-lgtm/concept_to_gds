#!/usr/bin/env bash
# Offline checks for kv_q8_block and kv_q8_head_tile.
#   check.sh /absolute/new-evidence-directory [MODEL.gguf CAPTURE_DIR]
# With a model and the capture directory from capture.cpp, also replays every
# captured head call over the real weights. PYTHON must provide numpy for that.
set -euo pipefail
if [[ $# != 1 && $# != 3 || $1 != /* ]]; then
    echo "usage: check.sh /absolute/evidence-directory [MODEL.gguf CAPTURE_DIR]" >&2
    exit 2
fi
out=$1
python=${PYTHON:-python3}
mkdir "$out"
cd "$(dirname "$0")"
rtl="rtl/kv_q8_block.v rtl/kv_q8_head_tile.v"

{ iverilog -V | sed -n 1p; verilator --version; yosys -V; cc --version | sed -n 1p; "$python" --version; } > "$out/tools.txt"
"$python" model.py > "$out/vectors.txt"
iverilog -g2012 -s kv_q8_head_tb -o "$out/sim.vvp" $rtl tb/kv_q8_head_tb.v
vvp "$out/sim.vvp" "+vectors=$out/vectors.txt" | tee "$out/sim.log"
grep -q '^PASS' "$out/sim.log"
verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL --top-module kv_q8_head_tile $rtl
for top in kv_q8_block kv_q8_head_tile; do
    yosys -Q -q -l "$out/synth-$top.log" \
        -p "read_verilog $rtl; synth_xilinx -family xcup -top $top -flatten -noiopad -noclkbuf; check -assert; stat"
done
cc -O2 -Wall -Wextra -Werror -std=c11 -shared -fPIC sw/kv_q8_head.c -o "$out/libkv_q8_head.so"
echo 'PASS: directed simulation, lint, UltraScale+ logic synthesis and host library build'

if [[ $# == 3 ]]; then
    model=$2
    captures=$3
    "$python" replay.py "$model" "$captures" "$out/replay" > "$out/replay-summary.json"
    verilator --cc --exe --build -O3 -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL --top-module kv_q8_head_tile \
        --Mdir "$out/obj" -CFLAGS -O2 -o replay $rtl tb/replay_main.cpp > "$out/verilator-build.log"
    "$python" check_replay.py "$out/obj/replay" "$model" "$out/replay" | tee "$out/replay.log"
    "$python" sw/test_head.py "$out/libkv_q8_head.so" "$model" "$out/replay" | tee "$out/host.log"
fi
