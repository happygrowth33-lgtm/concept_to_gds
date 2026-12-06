#!/usr/bin/env bash
# Package the bootgen-produced binary for xmutil under a distinct firmware name.
set -euo pipefail
if [[ $# != 2 || ! -s $1 || -e $2 ]]; then
    echo "Usage: $0 kv260-npu.bit.bin new-package-directory" >&2
    exit 2
fi
platform=$(cd "$(dirname "$0")" && pwd)
mkdir "$2"
cp "$1" "$2/kv260-gemma-dot.bit.bin"
sed 's/kv260-npu.bit.bin/kv260-gemma-dot.bit.bin/' "$platform/npu.dts" |
    dtc -@ -I dts -O dtb -o "$2/kv260-gemma-dot.dtbo" -
cp "$platform/shell.json" "$2/"
cd "$2"
if command -v sha256sum >/dev/null 2>&1; then
    sha256sum kv260-gemma-dot.bit.bin kv260-gemma-dot.dtbo shell.json > SHA256SUMS
else
    shasum -a 256 kv260-gemma-dot.bit.bin kv260-gemma-dot.dtbo shell.json > SHA256SUMS
fi
