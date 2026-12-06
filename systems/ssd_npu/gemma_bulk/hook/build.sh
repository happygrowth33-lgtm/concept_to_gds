#!/bin/sh
# ARM64 Linux, GCC 11.4, new output directory, pinned llama.cpp source.
set -eu
src=$(cd "$1" && pwd)
mkdir "$2"
out=$(cd "$2" && pwd)
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
cp -R "$src" "$out/src"
patch -o "$out/client.cpp" "$here/../../gemma_board/client.cpp" < "$here/../../gemma_evolution/client.patch"
python3 "$here/apply.py" "$out/src" "$out/client.cpp"
cmake -G Ninja -S "$out/src" -B "$out/build" -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_FLAGS=-mcpu=cortex-a53 -DCMAKE_CXX_FLAGS=-mcpu=cortex-a53 \
  -DGGML_NATIVE=OFF -DGGML_CPU_ARM_ARCH=armv8-a -DGGML_OPENMP=OFF -DGGML_BLAS=OFF \
  -DBUILD_SHARED_LIBS=ON -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF \
  -DLLAMA_BUILD_TOOLS=OFF -DLLAMA_BUILD_SERVER=OFF
cmake --build "$out/build" --target llama -j3
g++ -O2 -march=armv8-a -std=c++17 -I"$out/src/include" -I"$out/src/ggml/include" "$out/client.cpp" \
  -L"$out/build/bin" -Wl,-rpath-link,"$out/build/bin" -lllama -o "$out/build/bin/client"
cc -Wall -Wextra -Werror -O2 -shared -fPIC "$here/mock.c" -o "$out/mock.so"
(cd "$out/build/bin" && tar -czf "$out/runtime.tgz" client lib*.so)
