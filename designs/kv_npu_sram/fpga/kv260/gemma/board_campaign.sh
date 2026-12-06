#!/usr/bin/env bash
set -euo pipefail
base=$(cd "$(dirname "$0")" && pwd)
runtime="$base/q8dot"
evidence=$(mktemp -d "$base/pl-q8dot.XXXXXXXX")
echo "Candidate evidence $evidence"
export KV260_DOT_ROWS=16
# Qualify an actual inference row against the unchanged native ARM kernel first.
KV260_DOT_VERIFY=1 LD_LIBRARY_PATH="$runtime" "$runtime/client" \
    "$base/model.gguf" "$1" "The capital of France is" 16 > "$evidence/qualification.json" 2>"$evidence/qualification.stderr" || {
    tail -20 "$evidence/qualification.stderr" >&2
    exit 1
}
grep '^KV260_DOT' "$evidence/qualification.stderr"
python3 "$base/run-paired.py" --paired-dot --runtime "$runtime" --model "$base/model.gguf" \
    --reference "$base/baseline-01/reference.json" --threads "$1" --output "$evidence/timed" || {
    tail -20 "$(ls -t "$evidence/timed"/*.stderr | head -1)" >&2
    exit 1
}
grep -h '^KV260_DOT' "$evidence/timed"/timed-*.stderr
