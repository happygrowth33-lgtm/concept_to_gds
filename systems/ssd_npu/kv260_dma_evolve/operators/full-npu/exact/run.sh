#!/bin/bash
# Build and run the exact-replay check. Inputs are read-only.
set -eu
cd "$(dirname "$0")"
root=../../..
src="${LLAMA_SRC:-$root/kv260-gemma-board/build/local/src}"
model="${MODEL_PATH:-$root/kv260-gemma-board/build/local/model.gguf}"
lib="${LLAMA_LIB_BUILD:-$root/claude-kv260-compute/llama-build}"
prompts="$root/kv260-gemma-board/systems/ssd_npu/gemma_board/prompts.json"
c++ -O2 -std=c++17 -ffp-contract=off -Wall -I"$src/include" -I"$src/ggml/include" exact.cpp \
    "$lib/src/libllama.a" "$lib/ggml/src/libggml.a" "$lib/ggml/src/libggml-cpu.a" "$lib/ggml/src/libggml-base.a" \
    -framework Foundation -o exact
short=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['short'])" "$prompts")
storage=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['storage'])" "$prompts")
for n in "$@"; do
    ./exact "$model" "$n" short "$short" storage "$storage" > "raw-$n.json" 2> "run-$n.log"
done
shasum -a 256 "$model" "$lib/src/libllama.a" "$lib/ggml/src/libggml-cpu.a" "$prompts" exact.cpp raw-*.json \
    | sed "s#$root/##" > inputs.sha256
