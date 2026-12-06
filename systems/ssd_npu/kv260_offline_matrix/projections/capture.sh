#!/bin/bash
set -eu
cd "$(dirname "$0")"
src="${LLAMA_SRC:-../../../kv260-gemma-board/build/local/src}"
model="${MODEL_PATH:-../../../kv260-gemma-board/build/local/model.gguf}"
lib="${LLAMA_LIB_BUILD:-../../../claude-kv260-compute/llama-build}"
c++ -O2 -std=c++17 -ffp-contract=off -I"$src/include" -I"$src/ggml/include" capture.cpp "$lib/src/libllama.a" "$lib/ggml/src/libggml.a" "$lib/ggml/src/libggml-cpu.a" "$lib/ggml/src/libggml-base.a" -framework Foundation -o capture
./capture "$model" 'The capital of France is' 2 capture.bin > capture.json 2>capture.log
