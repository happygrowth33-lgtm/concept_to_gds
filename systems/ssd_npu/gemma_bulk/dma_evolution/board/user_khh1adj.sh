#!/bin/bash
set -euo pipefail
[[ "$EUID" -ne 0 && "$1" == KHH1 && "$2" == 6c9417f6bb14daf802094224c0639258d45ea6943815efd4a637799be72c2e94 ]]
cd /home/ubuntu/gemma-kv260/dma-evolve-v1
bulk=/home/ubuntu/gemma-kv260/bulk-v1
out=$(mktemp -d "$PWD/khh1adj.XXXXXXXX")
printf 'Evidence directory %s\n' "$out"
"$bulk/driver/khb_quiescent" > "$out/quiescence-start.json"
"$bulk/user/check_transport" > "$out/hp-smoke.jsonl"
"$bulk/fullhead/user/check_small" > "$out/hardware-fixtures.jsonl"
python3 khh1adj_trial.py "$out/model" 3
"$bulk/driver/khb_quiescent" > "$out/quiescence-end.json"
