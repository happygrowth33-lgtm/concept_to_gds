#!/usr/bin/env bash
# Vivado 2022.2, K26 board support, Bootgen and dtc must be on PATH.
set -euo pipefail
if [[ $# -lt 3 || $# -gt 4 || ! -d $1 || $2 != /* || -e $2 || ! $3 =~ ^kv260-(hp-bench|q8-row|head|head4)$ ]]; then
    echo 'usage: build.sh board-repo /absolute/new-output app-name [RTL-directory]' >&2
    exit 2
fi
board=$(cd "$1" && pwd)
dest=$2
app=$3
here=$(cd "$(dirname "$0")" && pwd)
rtl=$(cd "${4:-$here/../rtl}" && pwd)
mkdir -p "$dest/out" "$dest/package"
cd "$dest/out"
vivado -mode batch -nojournal -log vivado.log -source "$here/build.tcl" -tclargs "$board" project "$rtl" > stdout.log 2>&1
if grep -Ei '[|][[:space:]]*(Critical Warning|Error)[[:space:]]*[|]' drc.rpt; then exit 1; fi
echo 'all: { [destination_device = pl] image.bit }' > firmware.bif
bootgen -arch zynqmp -image firmware.bif -process_bitstream bin > bootgen.log
cd "$dest/package"
cp ../out/image.bit.bin "$app.bit.bin"
sed "s/APPNAME/$app/" "$here/bench.dts" | dtc -@ -I dts -O dtb -o "$app.dtbo" -
echo '{"shell_type":"XRT_FLAT","num_slots":"1"}' > shell.json
sha256sum "$app.bit.bin" "$app.dtbo" shell.json > SHA256SUMS
sha256sum -c SHA256SUMS
