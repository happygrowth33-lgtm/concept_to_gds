#!/usr/bin/env bash
# Run on the physical owner's Linux Vivado 2022.2 host.
set -euo pipefail
[[ $# == 2 ]] || { echo "usage: build.sh KV260_BOARD_REPO NEW_OUTPUT" >&2; exit 2; }
stage=$(cd "$(dirname "$0")" && pwd)
board=$(cd "$1" && pwd)
mkdir "$2"
out=$(cd "$2" && pwd)
(cd "$stage" && sha256sum -c SHA256SUMS > "$out/source-verified.log")
cd "$out"
ulimit -c 0
vivado -mode batch -nojournal -log vivado.log -source "$stage/build.tcl" -tclargs "$board" >stdout.log 2>&1
[[ -s image.bit ]]
if grep -E '^(WARNING|CRITICAL WARNING|ERROR).*(readmem|[Cc]ould not open|[Cc]annot open)' vivado.log; then exit 1; fi
if grep -Ei '[|][[:space:]]*(Critical Warning|Error)[[:space:]]*[|]' drc.rpt; then exit 1; fi
for gate in 'THREADS general.maxThreads 1' 'THREADS synth.maxThreads 1' 'PS_ONLY actual native RTL synthesized' \
    'CLOSED decoder max' 'CLOSED decoder min' 'CLOSED global max' 'CLOSED global min'; do
    grep -q "$gate" vivado.log
done
echo 'all: { [destination_device = pl] image.bit }' > firmware.bif
bootgen -arch zynqmp -image firmware.bif -process_bitstream bin >bootgen.log 2>&1
sha256sum image.bit image.bit.bin > payload.sha256
# The device-tree overlay needs dtc. A host without it runs package.sh on the collected output.
if command -v dtc >/dev/null; then bash "$stage/package.sh" "$out"; fi
