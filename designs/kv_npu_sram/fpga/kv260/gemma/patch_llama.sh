#!/usr/bin/env bash
set -euo pipefail
if (( $# != 1 )); then
    echo 'usage: patch_llama.sh /path/to/pristine/llama.cpp' >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
cd "$1"
file=ggml/src/ggml-cpu/ggml-cpu.c
# llama.cpp 5f7e166cbf7b9ca928c7fad990098ef32358ac75
echo "04065de81dc750cb39ecf78589c98087c27e4cb0f159e6b29447bc22bfc9e2f1  $file" | sha256sum -c -
patch -p1 < "$here/ggml.patch"
cp "$here/kv260_gemma_dot.h" "$here/../kv_gpio.h" "$(dirname "$file")/"
