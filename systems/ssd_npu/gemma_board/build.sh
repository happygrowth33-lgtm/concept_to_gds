#!/bin/sh
# Use an ARM64 Linux host with glibc compatible with the KV260 distribution.
set -eu
src=$1
out=$2
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
cmake -G Ninja -S "$src" -B "$out" -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=OFF \
 -DGGML_CPU_ARM_ARCH=armv8-a -DGGML_OPENMP=OFF -DGGML_BLAS=OFF -DBUILD_SHARED_LIBS=ON \
 -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_TOOLS=OFF -DLLAMA_BUILD_SERVER=OFF
cmake --build "$out" --target llama -j3
g++ -O2 -march=armv8-a -std=c++17 -I"$src/include" -I"$src/ggml/include" "$here/client.cpp" \
 -L"$out/bin" -Wl,-rpath-link,"$out/bin" -lllama -o "$out/bin/client"
