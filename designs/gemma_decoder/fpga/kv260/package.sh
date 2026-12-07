#!/usr/bin/env bash
# Assemble the firmware directory from a finished build output. Needs dtc.
set -euo pipefail
[[ $# == 1 ]] || { echo "usage: package.sh BUILD_OUTPUT" >&2; exit 2; }
stage=$(cd "$(dirname "$0")" && pwd)
out=$(cd "$1" && pwd)
sum() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
cd "$out"
sum -c payload.sha256
app=kv260-gemma-resident
mkdir package
cp image.bit.bin "package/$app.bit.bin"
dtc -@ -I dts -O dtb -o "package/$app.dtbo" "$stage/resident.dts"
echo '{"shell_type":"XRT_FLAT","num_slots":"1"}' >package/shell.json
(cd package && sum "$app.bit.bin" "$app.dtbo" shell.json >SHA256SUMS && sum -c SHA256SUMS)
