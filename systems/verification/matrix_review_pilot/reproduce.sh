#!/bin/sh
# Run from any directory in a clean evidence checkout.
set -eu
dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(git -C "$dir" rev-parse --show-toplevel)
: "${1:?Specify a new output directory to retain the replay}"
mkdir "$1"
out=$(CDPATH= cd -- "$1" && pwd)
cd "$dir"
# The blind matrix in each phase uses the same evaluator and checker.
for phase in 1 2; do
    export MATRIX_PHASE="$phase"
    if [ "$phase" = 1 ]; then
        src="$dir"
    else
        src="$dir/phase2"
    fi
    target="$out/phase$phase"
    mkdir "$target"
    (cd "$src/panel" && shasum -a 256 -c SHA256SUMS > "$target/panel-integrity.log")
    python3 "$src/panel/build_panel.py" --source "$repo" --out "$target/panel"
    cmp "$src/panel/SHA256SUMS" "$target/panel/SHA256SUMS"
    python3 evaluate.py "$target/run"
    python3 score.py "$target/run"
    python3 verify_replay.py "$src/primary" "$target/run" > "$target/verification.json"
    cat "$target/verification.json"
done
