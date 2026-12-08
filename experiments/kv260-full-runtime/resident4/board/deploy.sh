#!/bin/bash
# Launch only a separately hash-verified, root-owned deploy.sh and sealed directory.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
die() { printf '%s\n' "$2" >&2; exit "$1"; }
(( EUID == 0 && $# >= 2 )) || die 64 "expected root deploy.sh MANIFEST_SHA mode"
[[ $1 =~ ^[a-f0-9]{64}$ ]] || die 64 "invalid digest"
case $2 in
    measure|rollback-test) [[ $# == 2 ]] || die 64 "unexpected argument" ;;
    bracket) [[ $# == 3 && $3 =~ ^/var/tmp/kv260-ffn4-run[.][a-zA-Z0-9]+$ ]] || die 64 "expected previous qualification directory" ;;
    *) die 64 "unknown mode" ;;
esac
bundle=$(cd -- "$(dirname -- "$0")" && pwd -P)
[[ $bundle == /var/lib/kv260-ffn4/* && ${bundle%/*} == /var/lib/kv260-ffn4 ]] || die 77 "untrusted bundle location"
cd "$bundle"
for dir in / /var /var/lib /var/lib/kv260-ffn4 "$bundle"; do
    [[ ! -L $dir && $(stat -c %u "$dir") == 0 ]] || die 77 "untrusted parent"
    mode=$(stat -c %a "$dir")
    (( (8#$mode & 022) == 0 )) || die 77 "writable parent"
done
[[ -z $(find . \( ! -uid 0 -o -perm /022 -o ! \( -type d -o -type f \) \) -print -quit) ]] || die 77 "unsealed bundle"
printf '%s  SHA256SUMS\n' "$1" | sha256sum -c --strict - >/dev/null
sha256sum -c --strict SHA256SUMS >/dev/null
[[ $(find . -type f | wc -l) == $(( $(wc -l < SHA256SUMS) + 1 )) ]] || die 65 "unlisted file"
for tool in xmutil flock modinfo fdtget setpriv setfacl getfacl insmod rmmod taskset timeout; do command -v "$tool" >/dev/null; done
exec 9>/run/lock/kv260-pulse-counter.lock
flock -n 9 || die 75 "KV260 lease occupied"
app=kv260-gemma-resident-ffn4-m4-rl1
starter=k26-starter-kits
node=/dev/kv260-gemma-decoder-ffn4
module=gde1_ffn4
region=/proc/device-tree/fpga-full/firmware-name
overlays=/sys/kernel/config/device-tree/overlays
fwroot=/lib/firmware/xilinx/$app
out=$(mktemp -d /var/tmp/kv260-ffn4-run.XXXXXXXX)
echo "evidence $out"
exec 8>>"$out/rollback.log"
shopt -s nullglob
firmware() { if [[ -r $region ]]; then tr -d '\000' < "$region"; fi; }
image_is() {
    local current paths=("$overlays"/*)
    current=$(firmware)
    if [[ -z $1 ]]; then [[ -z $current && ${#paths[@]} == 0 ]]; return; fi
    [[ $current == "$1.bit.bin" && ${#paths[@]} == 1 && ${paths[0]} == "$overlays/${1}_image_"* &&
       $(cat /sys/class/fpga_manager/fpga0/state) == operating ]]
}
await_image() { for _ in {1..40}; do image_is "$1" && return 0; sleep .25; done; return 1; }
bind_driver() {
    if [[ ! -d /sys/module/$module ]]; then insmod "$bundle/$module.ko" || return 1; fi
    for _ in {1..20}; do
        [[ -c $node && $(readlink -f "/sys/class/misc/${node##*/}/device/driver/module") == "/sys/module/$module" ]] && return 0
        sleep .25
    done
    return 1
}
idle() { /usr/bin/python3 -I -B "$bundle/trial.py" quiet "$1" && [[ $(cat "/sys/module/$module/refcnt") == 0 ]]; }
verify_module() {
    local image_hash expected_geometry module_file="$bundle/$module.ko"
    expected_geometry=482648fbe38d845091225d5c99dda747f7bc29d72afc26e60ddd7846ce6dcadc
    image_hash=$(sha256sum "$bundle/firmware/$app.bit.bin") || return 1
    [[ $(modinfo -F name "$module_file") == "$module" && $(modinfo -F vermagic "$module_file") == "$(uname -r) "* &&
       $(modinfo -F gd4_geometry "$module_file") == "$expected_geometry" ]] || return 1
    modinfo -F gd4_image "$module_file" | grep -Fx -- "${image_hash%% *}" >/dev/null
}
rollback() {
    local rc=$1 observed
    if [[ -c $node ]]; then
        setfacl -b "$node" || return 71
        [[ $(stat -c '%u:%a' "$node") == 0:600 ]] || return 71
    fi
    observed=$(firmware)
    if [[ $observed == "$app.bit.bin" ]]; then
        await_image "$app" && bind_driver && idle unbind || return 72
        rmmod "$module" || return 73
        xmutil unloadapp 0 && await_image "" || return 74
    elif [[ -n $observed && $observed != "$starter.bit.bin" ]]; then return 74; fi
    [[ ! -d /sys/module/$module && ! -e $node ]] || return 74
    if [[ -z $(firmware) ]]; then await_image "" && xmutil loadapp "$starter" || return 75; fi
    await_image "$starter" || return 76
    echo "restored $starter.bit.bin, workload_rc=$rc"
    return "$rc"
}
restore() {
    local rc=$?
    trap '' PIPE HUP INT TERM
    trap - EXIT
    set +e
    rollback "$rc" >&8 2>&1
    local final=$?
    cat "$out/rollback.log" >&2 || :
    exit "$final"
}
image_is "$starter" || die 69 "sole starter overlay required"
for mod in gde1_ffn4 gde1 khh2 prj4 pfl1 khh khb spn1; do [[ ! -d /sys/module/$mod ]] || die 69 "module in use: $mod"; done
[[ ! -e $node ]] || die 69 "unexpected existing FFN4 node"
grep -aq KV260 /proc/device-tree/model || die 69 "wrong board"
verify_module || die 65 "incompatible module or missing image approval"
[[ $(id -u nobody) != 0 ]] || die 69 "missing workload user"
python3 -I -B trial.py preflight > "$out/package.json"
if [[ ! -e $fwroot ]]; then
    temp=$(mktemp -d /lib/firmware/xilinx/.gd4.XXXXXXXX)
    install -m0644 firmware/* "$temp/"
    chmod 0755 "$temp"
    mv -Tn -- "$temp" "$fwroot"
fi
[[ ! -L $fwroot && $(stat -c '%u:%a' "$fwroot") == 0:755 &&
   $(find "$fwroot" -mindepth 1 -maxdepth 1 -printf x | wc -c) -eq 3 ]] || die 65 "firmware directory mismatch"
for f in firmware/*; do
    dest=$fwroot/${f##*/}
    [[ ! -L $dest && $(stat -c '%u:%a' "$dest") == 0:644 ]] && cmp "$f" "$dest" || die 65 "firmware differs"
done
taskset -c 3 python3 -I -B board_state.py > "$out/preprogram.json"
if [[ $2 == bracket ]]; then
    [[ -f $bundle/bracket.sh && -f $bundle/bracket.py && -d $3 && ! -L $3 &&
       $(stat -c '%u:%a' "$3") == 0:700 ]] || die 65 "unsealed qualification or missing bracket files"
    [[ -z $(find "$3" \( ! -uid 0 -o -perm /022 -o ! \( -type d -o -type f \) \) -print -quit) ]] || die 65 "invalid qualification tree"
    source "$bundle/bracket.sh"
    taskset -c 3 python3 -I -B bracket.py freeze "$out" "$3"
    run_incumbent before
fi
trap '' PIPE
trap restore EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
xmutil unloadapp 0
await_image ""
xmutil loadapp "$app"
await_image "$app"
bind_driver
python3 -I -B trial.py live > "$out/live.json"
idle execute >> "$out/live.json"
[[ $(stat -c '%u:%a' "$node") == 0:600 ]] || die 77 "unexpected device mode"
setfacl -m u:nobody:rw "$node"
[[ $2 != rollback-test ]] || die 86 "injected failure after bind and grant"
# Controller retains root, immutable inputs and root-only logs. Children inherit neither lease nor rollback FD.
if [[ $2 == bracket ]]; then
    /usr/bin/timeout -k 15 2100 /usr/bin/taskset -c 3 /usr/bin/python3 -I -B bracket.py candidate "$out" 8>&- 9>&-
    trap '' HUP INT TERM
    trap - EXIT
    rollback 0 >&8 2>&1 || exit $?
    trap - HUP INT TERM
    run_incumbent after
    taskset -c 3 python3 -I -B bracket.py summary "$out"
else
    /usr/bin/timeout -k 15 2100 /usr/bin/taskset -c 3 /usr/bin/python3 -I -B trial.py measure "$out" 8>&- 9>&-
fi
