#!/bin/sh
# Build the two runtime library sets and identical client on ARM64 Ubuntu.
# Usage: build.sh /path/to/pinned/llama.cpp /absolute/build-directory
set -eu
src=$(cd "$1" && pwd)
mkdir -p "$2"
out=$(cd "$2" && pwd)
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
patch -o "$out/client.cpp" "$here/../gemma_board/client.cpp" < "$here/client.patch"
for tuning in generic a53; do
    set --
    if [ "$tuning" = a53 ]; then
        set -- -DCMAKE_C_FLAGS=-mcpu=cortex-a53 -DCMAKE_CXX_FLAGS=-mcpu=cortex-a53
    fi
    libbuild="$out/$tuning-build"
    cmake -G Ninja -S "$src" -B "$libbuild" -DCMAKE_BUILD_TYPE=Release \
        -DGGML_NATIVE=OFF -DGGML_CPU_ARM_ARCH=armv8-a -DGGML_OPENMP=OFF -DGGML_BLAS=OFF \
        -DBUILD_SHARED_LIBS=ON -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF \
        -DLLAMA_BUILD_TOOLS=OFF -DLLAMA_BUILD_SERVER=OFF "$@"
    cmake --build "$libbuild" --target llama -j3
    mkdir -p "$out/dist/$tuning"
    cp "$libbuild"/bin/lib*.so "$out/dist/$tuning/"
done
libs="$out/dist/generic"
g++ -O2 -march=armv8-a -std=c++17 -I"$src/include" -I"$src/ggml/include" "$out/client.cpp" \
    -L"$libs" -Wl,-rpath-link,"$libs" -lllama -o "$libs/client"
cp "$libs/client" "$out/dist/a53/"
tar -C "$out/dist" -czf "$out/gemma-evolution-runtime.tar.gz" generic a53
