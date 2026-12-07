#!/bin/bash
# Run the reviewed root-owned copy from /root. Arguments are the seven trusted
# SHA256 values for bitstream, dtbo, shell, khh.ko, khb_quiescent, pfl1.ko, pfl1_quiescent.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077

stage() { printf '[combo] %s\n' "$*" >&2; }
stop() { stage "$2"; exit "$1"; }

(( $# == 7 )) || stop 64 "Expected seven SHA256 arguments: bit dtbo shell khh khb_quiescent pfl1 pfl1_quiescent"
for digest in "$@"; do
    [[ $digest =~ ^[a-f0-9]{64}$ ]] || stop 64 "Invalid SHA256 digest"
done
(( EUID == 0 )) || stop 77 "Root-owned deployment copy required"
self=$(readlink -f -- "$0")
[[ $self == /root/* && $(stat -c %u "$self") == 0 ]] || stop 77 "Run a root-owned verified copy under /root"
self_mode=$(stat -c %a "$self")
(( (8#$self_mode & 022) == 0 )) || stop 77 "Wrapper writable by group or other"

base=/home/ubuntu/gemma-kv260/live-ffn-v1
bulk=/home/ubuntu/gemma-kv260/bulk-v1
app=kv260-head-prefill-dma
starter=k26-starter-kits
package=/home/ubuntu/gemma-kv260/dma-evolve-v1/package/$app
fwroot=/lib/firmware/xilinx/$app
region=/proc/device-tree/fpga-full/firmware-name
overlay=/sys/kernel/config/device-tree/overlays
manager=/sys/class/fpga_manager/fpga0/state
devices=(/dev/kv260-hp-bench /dev/kv260-prefill)
modules=(khh pfl1)
helpers=(khb_quiescent pfl1_quiescent)
sizes=(176 64)
bit_sha=$1

for tool in xmutil flock sha256sum install setfacl getfacl runuser timeout insmod rmmod; do
    command -v "$tool" >/dev/null || stop 69 "Missing tool $tool"
done
exec 9>/run/lock/kv260-pulse-counter.lock
flock -n 9 || stop 75 "KV260 board lock is held"
grep -aq KV260 /proc/device-tree/model || stop 69 "Unexpected board identity"
shopt -s nullglob
read_fw() { if [[ -r $region ]]; then tr -d '\000' < "$region"; fi; }
image_is() {
    local want=$1 current
    current=$(read_fw)
    local overlays=("$overlay"/*)
    if [[ -z $want ]]; then
        [[ -z $current && ${#overlays[@]} == 0 ]]
    else
        [[ $current == "$want.bit.bin" && ${#overlays[@]} == 1 &&
           ${overlays[0]} == "$overlay"/"$want"_image_* && $(cat "$manager") == operating ]]
    fi
}
await_image() {
    local want=$1
    for _ in {1..40}; do image_is "$want" && return 0; sleep 0.25; done
    stage "Image mismatch, wanted '${want:-empty}', observed '$(read_fw)'"
    return 1
}
image_is "$starter" || stop 69 "Expected the sole operating starter image at entry"
for mod in khh pfl1 khb; do
    [[ ! -d /sys/module/$mod ]] || stop 69 "Unexpected preloaded driver $mod"
done
for node in "${devices[@]}"; do [[ ! -e $node ]] || stop 69 "Unexpected candidate device $node"; done

private=$(mktemp -d /root/.kv260-head-prefill.XXXXXXXX)
chmod 0700 "$private"
# Open the board-side rollback sink while the original firmware is still running.
# Its FD is closed in the unprivileged workload.
exec 8>>"$private/rollback.log"
copy_check() {
    local src=$1 name=$2 digest=$3
    [[ -f $src ]] || stop 66 "Missing input $src"
    install -m 0600 -- "$src" "$private/$name"
    printf '%s  %s\n' "$digest" "$private/$name" | sha256sum -c -
}
stage "Verifying seven private artifact copies in $private"
copy_check "$package/$app.bit.bin" "$app.bit.bin" "$1"
copy_check "$package/$app.dtbo" "$app.dtbo" "$2"
copy_check "$package/shell.json" shell.json "$3"
copy_check "$bulk/fullhead/driver/khh.ko" khh.ko "$4"
copy_check "$bulk/driver/khb_quiescent" khb_quiescent "$5"
copy_check "/home/ubuntu/gemma-kv260/dma-evolve-v1/driver/pfl1.ko" pfl1.ko "$6"
copy_check "/home/ubuntu/gemma-kv260/dma-evolve-v1/driver/pfl1_quiescent" pfl1_quiescent "$7"
chmod 0700 "$private/khb_quiescent" "$private/pfl1_quiescent"
[[ -f /home/ubuntu/gemma-kv260/dma-evolve-v1/user_gen3.sh ]] || stop 66 "Missing unprivileged workload script"

ensure_driver() {
    local i=$1 mod=${modules[$1]} node=${devices[$1]}
    if [[ ! -d /sys/module/$mod ]]; then
        stage "Loading verified $mod with buffer_mib=${sizes[$i]}"
        insmod "$private/$mod.ko" "buffer_mib=${sizes[$i]}" || return 1
    fi
    local link=/sys/class/misc/${node##*/}/device/driver/module
    for _ in {1..20}; do
        [[ -c $node && $(readlink -f -- "$link") == "/sys/module/$mod" ]] && return 0
        sleep 0.25
    done
    stage "Missing device $node or unexpected driver binding for $mod"
    return 1
}
both_idle() {
    local i refs ok=0
    for i in 0 1; do
        stage "Checking exclusive ${modules[$i]} open, PL clock, and DMA idle"
        if ! "$private/${helpers[$i]}"; then ok=1; fi
        if ! refs=$(cat "/sys/module/${modules[$i]}/refcnt") || [[ $refs != 0 ]]; then
            stage "${modules[$i]} still has kernel references: ${refs:-unknown}"
            ok=1
        fi
    done
    return "$ok"
}
revoke_grants() {
    local node acl failed=0
    for node in "${devices[@]}"; do
        [[ -c $node ]] || continue
        if ! acl=$(getfacl -cp -- "$node"); then failed=1; continue; fi
        if grep -q '^user:ubuntu:' <<<"$acl"; then
            if ! setfacl -x u:ubuntu -- "$node"; then failed=1; fi
        fi
    done
    return "$failed"
}
rollback_body() (
    local rc=$1 i missing=0 observed
    stage "Starting rollback after workload/deployment exit $rc"
    if ! revoke_grants; then stop 71 "Could not revoke both device grants, retaining image"; fi
    observed=$(read_fw)
    if [[ $observed == "$app.bit.bin" ]]; then
        await_image "$app" || stop 72 "Candidate overlay state uncertain, retaining image"
        # Complete a signal-interrupted probe so both independent DMA guards can run.
        for i in 0 1; do ensure_driver "$i" || missing=1; done
        (( missing == 0 )) || stop 72 "Cannot attest both devices, retaining candidate and drivers"
        both_idle || stop 72 "Exclusive idle not proved on both devices, retaining candidate and drivers"
        for i in 1 0; do
            rmmod "${modules[$i]}" || stop 73 "Could not unload ${modules[$i]}, retaining image"
        done
        xmutil unloadapp 0 || stop 74 "Candidate unload failed"
        await_image "" || stop 74 "Candidate did not unload cleanly"
    elif [[ -n $observed && $observed != "$starter.bit.bin" ]]; then
        stop 74 "Unexpected firmware $observed, refusing reconfiguration"
    fi
    for i in 0 1; do
        [[ ! -d /sys/module/${modules[$i]} && ! -e ${devices[$i]} ]] ||
            stop 74 "Candidate driver or device remains, refusing starter reload"
    done
    if [[ -z $(read_fw) ]]; then
        await_image "" || stop 74 "Unable to confirm empty region before restoring starter"
        xmutil loadapp "$starter" || stop 75 "Starter load failed"
    fi
    await_image "$starter" || stop 76 "Exact starter restoration not confirmed"
    stage "Restored $(read_fw), benchmark/deployment exit=$rc"
    exit "$rc"
)
restore() {
    local rc=$?
    trap '' PIPE INT TERM HUP
    trap - EXIT
    set +e
    # Recovery tools also write to stdout/stderr. A disconnected launcher must
    # never turn an idle check or an xmutil operation into a broken-pipe error.
    rollback_body "$rc" >&8 2>&1
    local result=$?
    # This mirror is best effort. Preserve the result and private rollback.log.
    cat -- "$private/rollback.log" >&2 2>/dev/null || :
    exit "$result"
}

stage "Installing firmware package from verified copies"
install -d -m 0755 "$fwroot"
install -m 0644 "$private/$app.bit.bin" "$private/$app.dtbo" "$private/shell.json" "$fwroot/"
# Closed SSH pipes can deliver SIGPIPE to Bash builtins before EXIT runs.
# An EPIPE or interrupted child now enters the same rollback as other failures.
trap '' PIPE
trap restore EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
stage "Switching from $starter to $app"
xmutil unloadapp 0
await_image ""
xmutil loadapp "$app"
await_image "$app"
for i in 0 1; do ensure_driver "$i"; done
both_idle || stop 72 "Initial exclusive idle check failed"
for node in "${devices[@]}"; do
    [[ $(stat -c '%u:%a' "$node") == 0:600 ]] || stop 77 "Expected root-only candidate node $node"
    setfacl -m u:ubuntu:rw -- "$node"
done
stage "Executing unprivileged combined workload"
timeout -k 15 1500 runuser -u ubuntu -- /bin/bash "/home/ubuntu/gemma-kv260/dma-evolve-v1/user_gen3.sh" "$bit_sha" 8>&- 9>&-
