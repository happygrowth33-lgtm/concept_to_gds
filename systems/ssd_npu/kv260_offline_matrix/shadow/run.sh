#!/bin/bash
# Build and run the shadow. Reads the model, llama.cpp sources and libraries read-only.
set -eu
cd "$(dirname "$0")"
root=../../..
src="${LLAMA_SRC:-$root/kv260-gemma-board/build/local/src}"
model="${MODEL_PATH:-$root/kv260-gemma-board/build/local/model.gguf}"
lib="${LLAMA_LIB_BUILD:-$root/claude-kv260-compute/llama-build}"
prompts="$root/kv260-gemma-board/systems/ssd_npu/gemma_board/prompts.json"
c++ -O2 -std=c++17 -ffp-contract=off -Wall -I"$src/include" -I"$src/ggml/include" shadow.cpp \
    "$lib/src/libllama.a" "$lib/ggml/src/libggml.a" "$lib/ggml/src/libggml-cpu.a" "$lib/ggml/src/libggml-base.a" \
    -framework Foundation -o shadow
short=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['short'])" "$prompts")
storage=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['storage'])" "$prompts")
./shadow "$model" short "$short" storage "$storage" > raw.json 2> shadow.log
shasum -a 256 "$model" "$lib/src/libllama.a" "$lib/ggml/src/libggml-cpu.a" "$prompts" shadow.cpp raw.json \
    | sed "s#$root/##" > inputs.sha256
python3 check.py
