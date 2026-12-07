#!/bin/bash
set -euo pipefail
[[ "$EUID" -ne 0 && "$1" == KHH1 && "$2" == fa270649d544626eed8df360c90759aba8f40e0bb8af0dc23b93cd2b6c788aa6 ]]
cd /home/ubuntu/gemma-kv260/live-ffn-v1
bulk=/home/ubuntu/gemma-kv260/bulk-v1
out=$(mktemp -d "$PWD/retry213.XXXXXXXX")
printf 'Evidence directory %s\n' "$out"
"$bulk/driver/khb_quiescent" > "$out/quiescence-start.json"
"$bulk/user/check_transport" > "$out/hp-smoke.jsonl"
"$bulk/fullhead/user/check_small" > "$out/hardware-fixtures.jsonl"
python3 replay213.py "$out/model" 3
"$bulk/driver/khb_quiescent" > "$out/quiescence-end.json"
