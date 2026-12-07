#!/bin/bash
set -euo pipefail
[[ "$EUID" -ne 0 && $# == 1 && "$1" =~ ^[0-9a-f]{64}$ ]]
cd "/home/ubuntu/gemma-kv260/live-ffn-v1"
bulk="/home/ubuntu/gemma-kv260/bulk-v1"
out=$(mktemp -d "/home/ubuntu/gemma-kv260/dma-evolve-v1/gen1.XXXXXXXX")
snapshot_host() {
    date -u
    cat /proc/uptime /proc/loadavg /proc/pressure/cpu /proc/self/cgroup
    taskset -pc "$$"
    for item in /sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq /sys/class/thermal/thermal_zone*/temp /sys/class/hwmon/hwmon*/temp*_input; do
        [[ -r "$item" ]] && printf '%s %s\n' "$item" "$(cat "$item")"
    done
    ps -eo comm,stat,ni,psr,pcpu --sort=-pcpu | head -13 || true
}
snapshot_host > "$out/host-before.txt"
trap 'snapshot_host > "$out/host-after.txt"' EXIT
printf 'Evidence directory %s\n' "$out"
"$bulk/driver/khb_quiescent" > "$out/head-start.json"
/home/ubuntu/gemma-kv260/dma-evolve-v1/driver/pfl1_quiescent > "$out/prefill-start.json"
"$bulk/user/check_transport" > "$out/head-transport.jsonl"
"$bulk/fullhead/user/check_small" > "$out/head-fixtures.jsonl"
(cd pfl1_fixtures/vectors && sha256sum -c SHA256SUMS) > "$out/prefill-fixture-sha256.txt"
/home/ubuntu/gemma-kv260/dma-evolve-v1/runtime-gen1/check_transport pfl1_fixtures/vectors > "$out/prefill-fixtures.jsonl"
python3 /home/ubuntu/gemma-kv260/dma-evolve-v1/gen1_trial.py "$1" "$out/model"
"$bulk/driver/khb_quiescent" > "$out/head-end.json"
/home/ubuntu/gemma-kv260/dma-evolve-v1/driver/pfl1_quiescent > "$out/prefill-end.json"
printf 'Completed %s\n' "$out"
