#!/bin/bash
set -euo pipefail
[[ "$EUID" -ne 0 && "$1" == KHH2 && "$2" == baccdc8b192613ff22e19d579073371e015ceebf1e1f1e844b13ecd6c9990c9d ]]
cd /home/ubuntu/gemma-kv260/dma-evolve-v1
bulk=/home/ubuntu/gemma-kv260/bulk-v1
out=$(mktemp -d "$PWD/khh2.XXXXXXXX")
printf 'Evidence directory %s\n' "$out"
afi_bound=0
for node in /sys/bus/platform/devices/*; do
    [[ -r "$node/of_node/name" && -L "$node/driver" ]] || continue
    if [[ "$(tr -d '\000' < "$node/of_node/name")" == afi-head4 ]]; then
        readlink -f "$node/driver" > "$out/afi-driver.txt"
        afi_bound=1
        break
    fi
done
[[ "$afi_bound" -eq 1 ]]
"$bulk/driver/khb_quiescent" > "$out/quiescence-start.json"
"$bulk/user/check_transport" > "$out/hp-smoke.jsonl"
"$bulk/fullhead4/user/check_small" > "$out/four-port-fixtures.jsonl"
sha256sum "$bulk"/khh2/*.so "$bulk/libkhh2_user.so" "$bulk/fullhead4/user/check_small" "$bulk/fullhead4/driver/khh2.ko" khh2_trial.py > "$out/manifest.sha256"
python3 khh2_trial.py "$out/model" 3
"$bulk/driver/khb_quiescent" > "$out/quiescence-end.json"
