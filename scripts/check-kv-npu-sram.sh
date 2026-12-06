#!/usr/bin/env bash
# Run the KV subsystem gates and record evidence for the exact routed result.
set -euo pipefail
export LC_ALL=C
cd "$(dirname "$0")/.."
root="$PWD"
design="$root/designs/kv_npu_sram"
kernel="$root/designs/kv_attention"
sources="$kernel/rtl/kv_attention.v $design/rtl/kv_page_sram.v $design/rtl/kv_npu_sram.v"
python="$root/.tools/venv/bin/python"

if [[ $# -ne 1 || "$1" != /* ]]; then
    printf 'Usage: %s /absolute/path/to/new-build-directory\n' "$0" >&2
    exit 2
fi
if [[ ! -x "$python" || ! -f .tools/orfs/flow/Makefile ]]; then
    printf 'Run make setup first.\n' >&2
    exit 1
fi

output="$1"
mkdir "$output"
printf 'Evidence directory %s\n' "$output"

shasum -a 256 Makefile scripts/{check-kv-npu-sram.sh,check-gds.py,stream-gds.py,requirements.txt} \
    designs/kv_attention/{model.py,rtl/kv_attention.v} \
    designs/kv_npu_sram/{spec.md,config.mk,constraint.sdc,model.py,rtl/*.v,tb/*.v,formal/*} \
    > "$output/inputs.sha256"
{
    openroad -version
    yosys -V
    iverilog -V 2>/dev/null | sed -n '1p'
    git -C .tools/orfs rev-parse HEAD
    "$python" -c 'import klayout.db; print("KLayout", klayout.db.__version__)'
} > "$output/tools.txt"

make_args=(DESIGN=kv_npu_sram PLATFORM=nangate45 "RTL_FILES=$sources" "BUILD=$output" NUM_CORES=4)
run_logged() {
    local log="$1"
    shift
    if ! "$@" > "$log" 2>&1; then
        tail -40 "$log" >&2
        exit 1
    fi
}

printf 'Running RTL, formal, place and route, and GDSII checks\n'
run_logged "$output/check.log" make "${make_args[@]}" check
printf 'Running functional replay on the final mapped netlist\n'
run_logged "$output/netlist.log" make "${make_args[@]}" netlist-sim

verify="$output/verify/kv_npu_sram"
report="$output/results/nangate45/kv_npu_sram/base"
grep -E '^PASS: [0-9]+ bus requests|^WORKLOAD_CYCLES=' "$output/check.log" > "$output/rtl-counts.txt"
grep -E '^PASS: [0-9]+ bus requests|^WORKLOAD_CYCLES=' "$output/netlist.log" > "$output/netlist-counts.txt"
diff -u "$output/rtl-counts.txt" "$output/netlist-counts.txt"

"$python" "$design/model.py" --seed 6823 > "$output/replay-vectors.txt"
run_logged "$output/replay-rtl.log" vvp "$verify/sim.vvp" "+vectors=$output/replay-vectors.txt"
run_logged "$output/replay-netlist.log" vvp "$verify/netlist.vvp" "+vectors=$output/replay-vectors.txt"
diff -u "$output/replay-rtl.log" "$output/replay-netlist.log"

shasum -a 256 -c "$output/inputs.sha256" > "$output/inputs-check.log"
shasum -a 256 "$report"/6_final.{gds,v,sdc,spef,def} \
    "$verify"/{physical.json,formal.log,vectors.txt,netlist-vectors.txt,functional-cells.v} \
    "$output"/{inputs.sha256,tools.txt,check.log,netlist.log,replay-vectors.txt,replay-rtl.log,replay-netlist.log} \
    > "$output/artifacts.sha256"
shasum -a 256 -c "$output/artifacts.sha256" > "$output/artifact-check.log"
cat "$output/rtl-counts.txt"
printf 'PASS: independent RTL/netlist replay, post-route checks, and artifact integrity\n'
printf 'GDSII %s/6_final.gds\n' "$report"
