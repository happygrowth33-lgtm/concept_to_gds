#!/usr/bin/env bash
# Controller for the shared Mac/Lima Vivado 2022.2 guest. One heavy job at a time:
# it waits until no other Vivado process is alive in the guest, then runs build.sh on
# the frozen package and collects the evidence. It never touches the board.
set -euo pipefail
[[ $# == 3 && $3 =~ ^[a-f0-9]{64}$ ]] || { echo "usage: run-lima.sh FROZEN_STAGE NEW_ABSOLUTE_OUTPUT PINNED_ARCHIVE_SHA256" >&2; exit 2; }
[[ $2 = /* && ! -e $2 && -d $1/rtl && -f $1.tar ]] || { echo "need a frozen stage with its tar and a new absolute output" >&2; exit 2; }
stage=$(cd "$1" && pwd)
archive=$stage.tar
mkdir "$2"
dest=$(cd "$2" && pwd)
name=$(basename "$dest")
remote=/opt/vivado-installer/$name
board=${KV260_BOARD_REPO:-/opt/vivado-installer/kv260-pulse-counter.lWUTNfNe/board}
guest=(limactl shell vivado-kv260 --)
tools=("${guest[@]}" nerdctl exec)
box=vivado-kv260-tools
busy() {
    local listing
    listing=$("${guest[@]}" ps -eo stat=,comm=) || return 1
    [[ -n $listing ]] || return 1
    # Exclude zombies and identify actual tool processes, including the worker and reaper.
    # Inspect process names; a monitoring shell can contain the same tool names in its arguments.
    awk '$1 !~ /^Z/ && $2 ~ /^(vivado|parallel_synth|task_worker|bootgen)/ {print}' <<<"$listing"
}

(cd "$stage" && shasum -a 256 -c SHA256SUMS >"$dest/source-verified.log")
actual=$(shasum -a 256 "$archive" | cut -d' ' -f1)
[[ $actual == "$3" ]] || { echo 'wrong archive checksum' >&2; exit 2; }
shasum -a 256 "$archive" | sed "s#$archive#source.tar#" >"$dest/source-archive.sha256"
cp "$stage/source-manifest.json" "$dest/source-manifest.json"
date -u '+QUEUED %FT%TZ' >"$dest/job.log"
quiet=0
while [[ $quiet -lt 3 ]]; do
    # Three consecutive idle samples, so a job between two Vivado stages is not mistaken for a free guest.
    if ! existing=$(busy) || [[ -n $existing ]]; then quiet=0; else quiet=$((quiet+1)); fi
    [[ $quiet -lt 3 ]] && sleep "${QUEUE_POLL_SECONDS:-60}"
done
"${tools[@]}" "$box" mkdir "$remote"
"${tools[@]}" "$box" mkdir "$remote/stage"
"${tools[@]}" -i -w "$remote" "$box" sh -c 'cat > source.tar' <"$archive"
printf '%s  source.tar\n' "$3" | "${tools[@]}" -i -w "$remote" "$box" sha256sum -c - >"$dest/remote-archive-verified.log"
"${tools[@]}" -w "$remote" "$box" tar -xf source.tar -C stage
"${tools[@]}" -w "$remote/stage" "$box" sha256sum -c SHA256SUMS >"$dest/remote-source-verified.log"
"${guest[@]}" sh -c 'free -m; cat /proc/pressure/memory 2>/dev/null; uptime' >"$dest/guest-before.txt"
start=$("${guest[@]}" sh -c 'cut -d" " -f1 /proc/uptime')
date -u '+LAUNCH %FT%TZ' >>"$dest/job.log"
echo "remote $remote guest_uptime_at_launch $start" >>"$dest/job.log"
(
    while sleep "${MEMORY_SAMPLE_SECONDS:-30}"; do
        "${guest[@]}" sh -c 'date -u +%FT%TZ; free -m | sed -n 2,3p; ps -eo pid,ppid,rss,etime,comm | grep -E "vivado|parallel_synth|bootgen" | grep -v defunct' 2>/dev/null || true
    done >"$dest/memory.log"
) &
sampler=$!
trap 'kill $sampler 2>/dev/null || true' EXIT
rc=0
"${tools[@]}" -w "$remote" "$box" /var/tmp/khh2-tini -s -- bash -c '
    export LD_PRELOAD=/lib/x86_64-linux-gnu/libudev.so.1
    export PATH=/tools/Xilinx/Vivado/2022.2/bin:$PATH
    echo "tini-child $$ $(date -u +%FT%TZ)" > job-identity.txt
    exec bash stage/build.sh "$1" "$PWD/out"' build "$board" >"$dest/controller.log" 2>&1 || rc=$?
kill $sampler 2>/dev/null || true
date -u "+FINISH %FT%TZ rc=$rc" >>"$dest/job.log"
"${guest[@]}" sh -c "sudo -n dmesg | awk -v s=$start -F'[][]' '\$2+0>=s' | grep -iE 'out of memory|oom-kill|killed process' || true" >"$dest/oom.log" 2>&1
"${tools[@]}" "$box" cat "$remote/job-identity.txt" >"$dest/job-identity.txt" 2>/dev/null || true
mkdir "$dest/out"
"${tools[@]}" -w "$remote" "$box" sh -c 'cd out 2>/dev/null && tar -cf - $(ls source-verified.log stdout.log vivado.log bd-port-check.log generated_wrapper.v *.rpt bootgen.log payload.sha256 image.bit image.bit.bin synthesized.dcp 2>/dev/null)' | tar -xf - -C "$dest/out" || true
[[ $rc == 0 ]] || { echo "build failed rc=$rc; see $dest/out and $dest/oom.log" >&2; exit "$rc"; }
# Request a second digest receipt from the original container, independently of the bulk transfer.
origin=$(mktemp "$dest/origin.XXXXXXXX")
"${tools[@]}" -i -w "$remote" "$box" sh -s <"$stage/origin-sha256.sh" >"$origin"
(
    cd "$dest"
    awk '$2 ~ /^out\//' "$origin" | shasum -a 256 -c -
)
expected_stage=$(shasum -a 256 "$stage/SHA256SUMS" | cut -d' ' -f1)
grep -Fx "$expected_stage  stage/SHA256SUMS" "$origin" >/dev/null
ln "$origin" "$dest/origin.sha256"
rm "$origin"
bash "$stage/package.sh" "$dest/out"
(cd "$dest/out/package" && shasum -a 256 -c SHA256SUMS)
# Routed and packaged only. Permission to load it comes from the separate release binding.
echo "PACKAGED-UNQUALIFIED $dest/out/package" >>"$dest/job.log"
