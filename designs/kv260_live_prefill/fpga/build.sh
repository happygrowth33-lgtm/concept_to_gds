#!/usr/bin/env bash
# Linux host with Vivado 2022.2, bootgen and dtc on PATH.
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "Usage: $0 KV260_BOARD_REPOSITORY NEW_BUILD_DIRECTORY" >&2
    exit 2
fi
source_dir=$(cd "$(dirname "$0")" && pwd)
board_dir=$(cd "$1" && pwd)
out=$2
mkdir "$out"
cd "$out"
vivado -mode batch -nojournal -log vivado.log -source "$source_dir/build.tcl" -tclargs "$board_dir" project >stdout.log 2>&1
echo 'all: { [destination_device = pl] image.bit }' >firmware.bif
bootgen -arch zynqmp -image firmware.bif -process_bitstream bin >bootgen.log
app=kv260-head4-body4-prefill
mkdir package
cp image.bit.bin "package/$app.bit.bin"
sed "s/APPNAME/$app/" "$source_dir/bench.dts" | dtc -@ -I dts -O dtb -o "package/$app.dtbo" -
echo '{"shell_type":"XRT_FLAT","num_slots":"1"}' > package/shell.json
(cd package && sha256sum "$app.bit.bin" "$app.dtbo" shell.json > SHA256SUMS && sha256sum -c SHA256SUMS)
