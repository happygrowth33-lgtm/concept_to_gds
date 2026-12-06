#!/bin/bash
set -eu
cd "$(dirname "$0")"
src="${LLAMA_SRC:-../../../kv260-gemma-board/build/local/src}"
model="${MODEL_PATH:-../../../kv260-gemma-board/build/local/model.gguf}"
lib="${LLAMA_LIB_BUILD:-../../../claude-kv260-compute/llama-build}"
c++ -O2 -std=c++17 -ffp-contract=off -I"$src/include" -I"$src/ggml/include" capture.cpp "$lib/src/libllama.a" "$lib/ggml/src/libggml.a" "$lib/ggml/src/libggml-cpu.a" "$lib/ggml/src/libggml-base.a" -framework Foundation -o capture
./capture "$model" 'The capital of France is' 2 short.bin > short.json 2>short.log
./capture "$model" 'An SSD controller reads a page of key and value tensors from storage into memory. To compute attention for the next token, the accelerator must' 2 storage.bin > storage.json 2>storage.log
