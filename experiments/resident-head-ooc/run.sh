#!/usr/bin/env bash
# Manual execution in an idle Vivado 2022.2 Linux environment only.
set -euo pipefail
[[ $# == 2 && $1 =~ ^[0-9a-f]{64}$ && $2 = /* && ! -e $2 && ! -L $2 ]] || { echo 'usage: run.sh EXPECTED_SHA256SUMS_DIGEST NEW_ABSOLUTE_RESULTS_DIR' >&2; exit 2; }
root=$(cd "$(dirname "$0")" && pwd -P)
expected=$1
verify() {
    (cd "$root" && echo "$expected  SHA256SUMS" | sha256sum -c - && sha256sum -c SHA256SUMS >/dev/null) || exit 2
    # The frozen list also covers every file offered to Vivado through a glob.
    (cd "$root" && find stage/rtl stage/include stage/memory -type f | LC_ALL=C sort) | cmp - "$root/stage-files.txt" || exit 2
}
verify
mkdir "$2"
out=$(cd "$2" && pwd -P)
ulimit -c 0
for period in 8.000 6.000 5.000; do
    verify
    mkdir "$out/$period"
    (cd "$out/$period" && vivado -mode batch -nojournal -log vivado.log -source "$root/route.tcl" -tclargs "$root" "$period" >stdout.log 2>&1)
    (cd "$out/$period" && grep -E "^HEAD_OOC_DONE xck26-sfvc784-2LV-c $period [0-9]+$" vivado.log >/dev/null &&
        sha256sum *.rpt vivado.log paths.tsv > reports.sha256 && printf '%s\n' "$expected" > recipe.sha256)
done
