#!/bin/sh
set -eu
cd "$(dirname "$0")"
newdir=$1
mkdir "$newdir"
prefix='read_verilog fence_miter.v; prep -top fence_miter;'
yosys -Q -T -p "$prefix sat -verify -prove ambiguity_proof 1 -prove singleton_proof 1 -show-inputs -show-outputs" > "$newdir/proof.log"
yosys -Q -T -p "$prefix sat -set bad_exists 1 -set first_bad_a 6 -set first_bad_b 11 -set guessed_good 6 -show-inputs -show-outputs" > "$newdir/witness.log"
if yosys -Q -T -p "$prefix sat -verify -prove lossless_burst 1 -set bad_exists 1 -set first_bad_a 6" > "$newdir/rejected.log" 2>&1; then
    echo 'Unexpected successful proof for speculative burst' >&2
    exit 1
fi
grep -F 'SAT proof finished - no model found: SUCCESS!' "$newdir/proof.log" >/dev/null
grep -F 'proof did fail' "$newdir/rejected.log" >/dev/null
grep -E '^[[:space:]]+\\(first_bad_|guessed_good|strict_count|burst_bresp|strict_mask|burst_visible|observation_equal|lossless_burst)' "$newdir/witness.log"
