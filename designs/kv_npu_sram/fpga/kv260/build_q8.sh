#!/usr/bin/env bash
# Requires the KV260 board definition, Vivado with K26 support, bootgen, and dtc.
set -euo pipefail
if [[ $# != 2 || ! -d $1 || $2 != /* || -e $2 ]]; then
    echo "Usage: $0 kv260-board-repo /absolute/new-run-directory" >&2
    exit 2
fi
board_repo=$(cd "$1" && pwd)
run=$2
platform=$(cd "$(dirname "$0")" && pwd)
subsystem=$(cd "$platform/../.." && pwd)
attention=$(cd "$subsystem/../kv_attention" && pwd)
mkdir -p "$run/src" "$run/out"
cp "$platform/build.tcl" "$platform/kv_npu_kv260.v" "$subsystem"/rtl/*.v \
    "$attention/rtl/kv_attention.v" "$run/src/"
cd "$run"
sha256sum src/* > rtl.sha256
vivado -mode batch -nojournal -log out/vivado.log -source src/build.tcl \
    -tclargs src "$board_repo" out > out/stdout.log 2>&1
cd out
if grep -Ei '[|][[:space:]]*(Critical Warning|Error)[[:space:]]*[|]' drc.rpt; then
    echo "Critical or error-level routed DRC findings" >&2
    exit 1
fi
echo 'all: { [destination_device = pl] kv260-npu.bit }' > firmware.bif
bootgen -arch zynqmp -image firmware.bif -process_bitstream bin > bootgen.log
bash "$platform/package_q8.sh" "$PWD/kv260-npu.bit.bin" "$run/package"
cd "$run/package"
sha256sum -c SHA256SUMS
