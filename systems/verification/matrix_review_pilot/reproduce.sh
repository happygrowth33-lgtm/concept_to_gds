#!/bin/sh
# Run from any directory in a clean evidence checkout.
set -eu
dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(git -C "$dir" rev-parse --show-toplevel)
: "${1:?Specify a new output directory to retain the replay}"
mkdir "$1"
out=$(CDPATH= cd -- "$1" && pwd)
cd "$dir"
(cd panel && shasum -a 256 -c SHA256SUMS > "$out/panel-integrity.log")
python3 panel/build_panel.py --source "$repo" --out "$out/panel"
cmp panel/SHA256SUMS "$out/panel/SHA256SUMS"
python3 evaluate.py "$out/run"
python3 score.py "$out/run"
python3 verify_replay.py primary "$out/run" > "$out/verification.json"
cat "$out/verification.json"
