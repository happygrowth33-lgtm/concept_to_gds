#!/usr/bin/env bash
set -euo pipefail
[[ "$EUID" -ne 0 && "$1" == KHH2 ]]
cd /home/ubuntu/gemma-kv260/bulk-v1
out=$(mktemp -d "$PWD/run-KHH2.XXXXXXXX")
printf 'Evidence directory %s\n' "$out"
driver/khb_quiescent > "$out/quiescence-start.json"
user/check_transport > "$out/hp-smoke.jsonl"
fullhead4/user/check_small > "$out/hardware-fixtures.json"
python3 board_trial.py --kind KHH2 --bitstream-sha256 "$2" --out "$out/model"
driver/khb_quiescent > "$out/quiescence-end.json"
printf 'Completed %s\n' "$out"
