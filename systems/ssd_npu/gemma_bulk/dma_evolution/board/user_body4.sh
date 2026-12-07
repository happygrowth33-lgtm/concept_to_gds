#!/bin/bash
set -euo pipefail
[[ $EUID -ne 0 && $# == 1 && $1 =~ ^[a-f0-9]{64}$ ]]
cd /home/ubuntu/gemma-kv260/dma-evolve-v1
app=kv260-head4-body4-prefill
bit=$PWD/package/$app/$app.bit.bin
printf '%s  %s\n' "$1" "$bit" | sha256sum -c -
out=$(mktemp -d "$PWD/composite.XXXXXXXX")
printf 'Evidence directory %s\n' "$out"
bulk=/home/ubuntu/gemma-kv260/bulk-v1
for when in before after; do
    date -u +%FT%TZ > "$out/$when.utc"
    cat /proc/pressure/cpu /proc/loadavg > "$out/$when.host"
    "$bulk/driver/khb_quiescent" > "$out/$when.head.json"
    ./body4/driver/prj4_quiescent > "$out/$when.four.json"
    ./body4/fifth/driver/pfl1_quiescent > "$out/$when.fifth.json"
    [[ $when != before ]] || python3 prg1_trial.py full "$out/model" --transport all \
        --firmware "$bit" --head-module "$bulk/fullhead4/driver/khh2.ko" \
        --body4-module "$PWD/body4/driver/prj4.ko" --fifth-module "$PWD/body4/fifth/driver/pfl1.ko" \
        --pins "$PWD/body4/owner-pins.json"
done
printf 'Completed %s\n' "$out"
