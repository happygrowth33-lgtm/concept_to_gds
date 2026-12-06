#!/usr/bin/env bash
# Controller for the shared Mac/Lima development system. Source checkout must be clean.
set -euo pipefail
src=$1
dest=$2
app=$3
[[ $dest = /* && ! -e $dest && -d $src/rtl ]]
mkdir -p "$dest/out" "$dest/package"
src=$(cd "$src" && pwd)
dest=$(cd "$dest" && pwd)
remote="/opt/vivado-installer/$(basename "$dest")"
container=(limactl shell vivado-kv260 -- nerdctl exec)
"${container[@]}" vivado-kv260-tools mkdir "$remote"
commit=$(git -C "$src" rev-parse HEAD)
prefix=$(git -C "$src" rev-parse --show-prefix)
root=$(git -C "$src" rev-parse --show-toplevel)
mkdir "$dest/source"
if git -C "$root" cat-file -e "$commit:${prefix}fpga" 2>/dev/null; then
    git -C "$root" archive "$commit:${prefix%/}" rtl fpga > "$dest/source.tar"
    tar -xf "$dest/source.tar" -C "$dest/source"
else
    git -C "$root" archive "$commit:${prefix%/}" rtl | tar -xf - -C "$dest/source"
    git -C "$root" archive "$commit:designs/kv260_hp_bench" fpga | tar -xf - -C "$dest/source"
    tar --no-xattrs -C "$dest/source" -cf "$dest/source.tar" rtl fpga
fi
(cd "$dest/source" && shasum -a256 rtl/*.v fpga/*) > "$dest/sources.sha256"
echo "$commit" > "$dest/source-commit"
shasum -a256 "$dest/source.tar" > "$dest/source-archive.sha256"
"${container[@]}" -i vivado-kv260-tools tar -xf - -C "$remote" < "$dest/source.tar"
"${container[@]}" -i -w "$remote" vivado-kv260-tools sha256sum -c - < "$dest/sources.sha256"
src="$dest/source"
"${container[@]}" -w "$remote" vivado-kv260-tools /var/tmp/khh2-tini -s -- bash -c 'set -eu
mkdir out; cd out
ulimit -c 0
export LD_PRELOAD=/lib/x86_64-linux-gnu/libudev.so.1
export PATH=/tools/Xilinx/Vivado/2022.2/bin:$PATH
vivado -mode batch -nojournal -log vivado.log -source ../fpga/build.tcl -tclargs /opt/vivado-installer/kv260-pulse-counter.lWUTNfNe/board project > stdout.log 2>&1
if grep -Ei "[|][[:space:]]*(Critical Warning|Error)[[:space:]]*[|]" drc.rpt; then exit 1; fi
echo "all: { [destination_device = pl] image.bit }" > firmware.bif
bootgen -arch zynqmp -image firmware.bif -process_bitstream bin > bootgen.log 2>&1
sha256sum image.bit image.bit.bin > payload.sha256'
"${container[@]}" -w "$remote/out" vivado-kv260-tools tar -cf - image.bit image.bit.bin payload.sha256 stdout.log vivado.log timing.rpt drc.rpt utilization.rpt route.rpt bootgen.log | tar -xf - -C "$dest/out"
(cd "$dest/out" && shasum -a256 -c payload.sha256)
cd "$dest/package"
cp ../out/image.bit.bin "$app.bit.bin"
sed "s/APPNAME/$app/" "$src/fpga/bench.dts" | dtc -@ -I dts -O dtb -o "$app.dtbo" -
echo '{"shell_type":"XRT_FLAT","num_slots":"1"}' > shell.json
shasum -a256 "$app.bit.bin" "$app.dtbo" shell.json > SHA256SUMS
shasum -a256 -c SHA256SUMS
