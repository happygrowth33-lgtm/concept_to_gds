#!/usr/bin/env bash
# Unprivileged child only. Native tools, runtime and inputs are prepared in this directory.
set -euo pipefail
[[ "$EUID" -ne 0 ]]
cd /home/ubuntu/gemma-kv260/bulk-v1
image=$1
bit_hash=$2
out=$(mktemp -d "$PWD/run-${image}.XXXXXXXX")
printf 'Evidence directory %s\n' "$out"
board_state(){
  date -u
  cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_{cur_freq,governor}
  for t in /sys/class/thermal/thermal_zone*/temp; do [[ ! -r "$t" ]] || cat "$t"; done
}
board_state > "$out/state-before.txt"
driver/khb_negative > "$out/kernel-negative.txt"
driver/khb_quiescent > "$out/quiescence-start.json"
user/check_transport > "$out/hp-smoke.jsonl"
python3 user/check_row.py ./libkhc_user.so > "$out/row.json" 2> "$out/row.stderr"
./bw > "$out/bandwidth.jsonl"
python3 check_bw.py "$out/bandwidth.jsonl" > "$out/bandwidth.json"
python3 board_trial.py --bitstream-sha256 "$bit_hash" --out "$out/model"
driver/khb_quiescent > "$out/quiescence-end.json"
board_state > "$out/state-after.txt"
printf 'Completed %s\n' "$out"
