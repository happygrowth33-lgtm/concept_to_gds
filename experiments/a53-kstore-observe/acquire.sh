#!/usr/bin/env bash
set -euo pipefail
umask 077
client=$1
runtime=$2
model=$3
include=$4
export LD_LIBRARY_PATH="$runtime"
unset LD_PRELOAD FC_CAPTURE_GATHER FC_CAPTURE_KV_STORE
export KHH_ENABLE=0 PFL_ENABLE=0
date -u -Iseconds > start.utc
cat /proc/sys/kernel/random/boot_id > boot-id
uname -r > kernel
cat /proc/loadavg > loadavg.begin
sha256sum "$client" "$model" "$include/ggml.h" "$runtime"/lib{llama,ggml,ggml-cpu,ggml-base}.so > identity.sha256
ldd "$client" > ldd.txt
nm "$client" | awk '$3=="_ZL3seq" || $3=="_ZL11graph_index" || $3=="_ZL7observeP11ggml_tensorbPv"' > nm.txt
test "$(wc -l < nm.txt)" -eq 3
g++ -O0 -I"$include" layout.cpp -o layout
./layout > layout.txt
gdb --version | head -1 > gdb-version
printf '%s\n' 'set pagination off' 'set confirm off' 'set disable-randomization off' \
    "start $model \"The capital of France is\" 2 short >short.result.json 2>short.stderr" \
    'source native_tap.py' > run.gdb
timeout 70 gdb --quiet --batch --nx -x run.gdb "$client" >gdb.log 2>&1
test -s s582.stored.f16
sha256sum short.nodes.tsv short.proj.bin
cat short.result.json
cat /proc/loadavg > loadavg.end
date -u -Iseconds > end.utc
