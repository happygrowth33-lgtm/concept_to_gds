#!/bin/sh
# Build on ARM64 Linux with a GCC/glibc ABI that matches the KV260.
set -eu
src=$(cd "$1" && pwd)
mkdir -p "$2"
out=$(cd "$2" && pwd)
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
mkdir "$out/instrumented"
cp -R "$src/." "$out/instrumented/"
cp "$here/../gemma_board/client.cpp" "$out/client.cpp"
python3 "$here/instrument.py" "$out/instrumented" "$out/client.cpp"
"$here/../gemma_board/build.sh" "$out/instrumented" "$out/build"
g++ -O2 -march=armv8-a -std=c++17 \
    -I"$out/instrumented/include" -I"$out/instrumented/ggml/include" "$out/client.cpp" \
    -L"$out/build/bin" -Wl,-rpath-link,"$out/build/bin" -lllama -o "$out/build/bin/client"
