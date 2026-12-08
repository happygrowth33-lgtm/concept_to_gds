#!/usr/bin/env bash
# Build one revision's linked gemma_decoder_kv260 and replay the frozen seven-position request.
# usage: ffn_system.sh REVISION TENSOR_MANIFEST FIXTURE NEW_OUTPUT normal|stalls CYCLE_LIMIT fused|striped [READ_LATENCY WRITE_LATENCY]
set -euo pipefail
[[ $# == 7 || $# == 9 ]] || { sed -n 2,3p "$0" >&2; exit 2; }
umask 077
here=$(cd "$(dirname "$0")" && pwd)
revision=$(git -C "$here" rev-parse "$1^{commit}")
manifest=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
fixture=$(cd "$3" && pwd)
mkdir "$4"
out=$(cd "$4" && pwd)
git -C "$(git -C "$here" rev-parse --show-toplevel)" archive "$revision" designs | tar -x -C "$out"
printf '%s\n' "$revision" >"$out/system-revision"
decoder="$out/designs/gemma_decoder"
python3 "$decoder/prepare_system.py" "$manifest" "$out/native"
# The simulated ROM must be the one the fixture's expected descriptors were resolved from.
cmp "$fixture/deck.hex" "$out/native/deck.hex"
cmp "$fixture/deck.vh" "$out/native/deck.vh"
# A striped run must be the integrated four-port FFN before any cycle is simulated.
if [[ $7 == striped ]]; then python3 "$here/ffn_source_gate.py" "$out/native" "$manifest" >"$out/source-gate.json"; fi
python3 "$here/make_top.py" "$decoder/rtl/gemma_decoder_kv260.sv" "$out/observed_decoder.sv"
cd "$out/native"
verilator --cc --exe --build -j 2 -O2 -CFLAGS '-std=c++17 -O2' -Wno-fatal --top-module observed_decoder \
    --Mdir "$out/obj" -f sources.f "$out/observed_decoder.sv" "$here/ffn_system.cpp" >"$out/build.log" 2>&1
rc=0
"$out/obj/Vobserved_decoder" "$fixture" "$5" "$6" "$7" "$out" "${@:8}" >"$out/full.csv" 2>"$out/full.err" || rc=$?
printf '%s\n' "$rc" >"$out/full.code"
[[ $rc == 0 ]] || { cat "$out/full.err" >&2; exit "$rc"; }
