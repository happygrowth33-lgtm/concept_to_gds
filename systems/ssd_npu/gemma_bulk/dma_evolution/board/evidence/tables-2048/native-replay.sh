#!/bin/bash
set -euo pipefail
lib=/home/ubuntu/gemma-kv260/bulk-v1/khh1
inc=/home/ubuntu/gemma-kv260/dma-evolve-v1/nativeflash.3le5bS2G/bundle/include
cc -std=c11 -O2 -I"$inc" native_rope.c -L"$lib" -Wl,-rpath-link,"$lib" -lggml-cpu -lggml-base -lggml -lm -o native_rope
nm -D native_rope | grep -E ' U ggml_rope_ext$'
sha256sum native_rope.c native_rope "$lib"/lib{ggml-cpu,ggml-base,ggml}.so
env LD_LIBRARY_PATH="$lib" timeout 60 taskset -c 0-2 ./native_rope rope-local.bin rope-global.bin
