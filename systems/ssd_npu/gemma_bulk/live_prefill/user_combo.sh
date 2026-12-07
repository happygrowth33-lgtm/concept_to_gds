#!/bin/bash
set -euo pipefail
[[ "$EUID" -ne 0 && $# == 1 && "$1" =~ ^[0-9a-f]{64}$ ]]
cd "/home/ubuntu/gemma-kv260/live-ffn-v1"
bulk="/home/ubuntu/gemma-kv260/bulk-v1"
out=$(mktemp -d "$PWD/run-combo.XXXXXXXX")
printf 'Evidence directory %s\n' "$out"
"$bulk/driver/khb_quiescent" > "$out/head-start.json"
pfl1_driver/pfl1_quiescent > "$out/prefill-start.json"
"$bulk/user/check_transport" > "$out/head-transport.jsonl"
"$bulk/fullhead/user/check_small" > "$out/head-fixtures.jsonl"
(cd pfl1_fixtures/vectors && sha256sum -c SHA256SUMS) > "$out/prefill-fixture-sha256.txt"
pfl1_fixtures/check_pfl1 pfl1_fixtures/vectors > "$out/prefill-fixtures.jsonl"
python3 combo_trial.py "$1" "$out/model"
"$bulk/driver/khb_quiescent" > "$out/head-end.json"
pfl1_driver/pfl1_quiescent > "$out/prefill-end.json"
printf 'Completed %s\n' "$out"
