#!/bin/bash
# Run a reviewed, SHA-verified root-owned copy, supplying expected artifact digests.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[[ "$EUID" -eq 0 && "$#" -eq 5 ]]
for digest in "$@"; do [[ "$digest" =~ ^[a-f0-9]{64}$ ]]; done
bit_sha=$1 dtbo_sha=$2 shell_sha=$3 module_sha=$4 helper_sha=$5
base=/home/ubuntu/gemma-kv260/bulk-v1
app=kv260-head4
previous=k26-starter-kits
staged=/home/ubuntu/gemma-kv260/dma-evolve-v1/package/$app
fwroot=/lib/firmware/xilinx/$app
region=/proc/device-tree/fpga-full/firmware-name
overlay=/sys/kernel/config/device-tree/overlays
device=/dev/kv260-hp-bench
exec 9>/run/lock/kv260-pulse-counter.lock
flock -n 9
grep -aq KV260 /proc/device-tree/model
read_fw(){ if [[ -r "$region" ]]; then tr -d '\000' < "$region"; fi; }
expect_fw(){
    local expected=$1
    for _ in {1..40}; do [[ "$(read_fw)" != "$expected" ]] || return 0; sleep 0.25; done
    printf 'Expected firmware %s; observed %s\n' "$expected" "$(read_fw)" >&2
    return 1
}
shopt -s nullglob
overlays=("$overlay"/*)
[[ "$(read_fw)" == "$previous.bit.bin" && "${#overlays[@]}" -eq 1 && "${overlays[0]}" == "$overlay"/"$previous"_image_* ]]
[[ ! -e /sys/module/khh2 && ! -e "$device" ]]
private=$(mktemp -d /root/.kv260-khh.XXXXXXXX)
chmod 0700 "$private"
copy_check(){
    local source=$1 name=$2 want=$3
    install -m 0600 -- "$source" "$private/$name"
    printf '%s  %s\n' "$want" "$private/$name" | sha256sum -c -
}
copy_check "$staged/$app.bit.bin" "$app.bit.bin" "$bit_sha"
copy_check "$staged/$app.dtbo" "$app.dtbo" "$dtbo_sha"
copy_check "$staged/shell.json" shell.json "$shell_sha"
copy_check "$base/fullhead4/driver/khh2.ko" khh2.ko "$module_sha"
copy_check "$base/driver/khb_quiescent" quiescent "$helper_sha"
chmod 0700 "$private/quiescent"
install -d -m 0755 "$fwroot"
install -m 0644 "$private/$app.bit.bin" "$private/$app.dtbo" "$private/shell.json" "$fwroot/"
granted=0
restore(){
    local result=$?
    trap - EXIT INT TERM HUP
    set +e
    if [[ -e /sys/module/khh2 ]]; then
        if ((granted)); then
            setfacl -x u:ubuntu "$device" || exit 71
            if ! "$private/quiescent"; then
                echo 'DMA is not confirmed quiescent; module, buffer and firmware remain in place.' >&2
                exit 72
            fi
        fi
        rmmod khh2 || exit 73
    fi
    if [[ "$(read_fw)" == "$app.bit.bin" ]]; then xmutil unloadapp 0 && expect_fw "" || exit 74; fi
    if [[ -z "$(read_fw)" ]]; then xmutil loadapp "$previous" || exit 75; fi
    expect_fw "$previous.bit.bin" || exit 76
    printf 'Restored %s, benchmark exit=%d\n' "$(read_fw)" "$result"
    exit "$result"
}
trap restore EXIT
trap 'exit 130' INT TERM HUP
xmutil unloadapp 0
expect_fw ""
xmutil loadapp "$app"
expect_fw "$app.bit.bin"
[[ "$(cat /sys/class/fpga_manager/fpga0/state)" == operating ]]
# The probe allocates CMA. Before granting access there have been no submitted reads.
for size in 176; do
    insmod "$private/khh2.ko" buffer_mib="$size"
    for _ in {1..12}; do [[ ! -c "$device" ]] || break; sleep 0.25; done
    if [[ -c "$device" ]]; then break; fi
    rmmod khh2
done
[[ -c "$device" ]]
"$private/quiescent"
setfacl -m u:ubuntu:rw "$device"
granted=1
timeout -k 20 1200 runuser -u ubuntu -- /bin/bash "/home/ubuntu/gemma-kv260/dma-evolve-v1/user_khh2.sh" KHH2 "$bit_sha"
