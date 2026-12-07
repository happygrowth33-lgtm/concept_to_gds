#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
exec > job.log 2>&1
date -u
test "$(tr -d '\000' < /proc/device-tree/fpga-full/firmware-name)" = k26-starter-kits.bit.bin
test ! -e /dev/kv260-prefill
sha256sum -c inputs.sha256
lib=/home/ubuntu/gemma-kv260/bulk-v1/khh1
inc=/home/ubuntu/gemma-kv260/dma-evolve-v1/nativeflash.3le5bS2G/bundle/include
export LD_LIBRARY_PATH="$lib"
g++ -O2 -march=armv8-a -ffp-contract=off -std=c++17 -I"$inc" exact-board/exact_board2.cpp -L"$lib" -Wl,-rpath,"$lib" -lllama -lggml -lggml-cpu -lggml-base -o exact_board2
sha256sum ./exact_board2 "$lib"/lib*.so /home/ubuntu/gemma-kv260/model.gguf /home/ubuntu/gemma-kv260/prompts.json "$inc"/llama.h "$inc"/ggml.h > source-target.sha256
ldd ./exact_board2 > linked.txt
short=$(python3 -c 'import json;print(json.load(open("/home/ubuntu/gemma-kv260/prompts.json"))["short"])')
storage=$(python3 -c 'import json;print(json.load(open("/home/ubuntu/gemma-kv260/prompts.json"))["storage"])')
./exact_board2 /home/ubuntu/gemma-kv260/model.gguf 128 short "$short" storage "$storage" > board2-128.partial 2> run.log
python3 -m json.tool board2-128.partial >/dev/null
mv board2-128.partial board2-128.json
date -u
