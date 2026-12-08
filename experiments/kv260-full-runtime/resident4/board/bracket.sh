# Sourced exclusively from the manifest-verified board bundle under the existing board lease.
run_incumbent() (
    set -euo pipefail
    # EXIT handlers outlive function-local bindings on some Bash versions.
    phase=$1 inc=kv260-head4 driver=khh2 incnode=/dev/kv260-hp-bench
    src=$bundle/khh2 installed=/lib/firmware/xilinx/kv260-head4
    image_is "$starter" && [[ ! -e $incnode && ! -e /sys/module/$driver ]] || exit 69
    [[ $(modinfo -F name "$src/khh2.ko") == "$driver" &&
       $(modinfo -F vermagic "$src/khh2.ko") == "$(uname -r) "* ]] || exit 65
    if [[ ! -e $installed ]]; then
        local fwtmp
        fwtmp=$(mktemp -d /lib/firmware/xilinx/.khh2.XXXXXXXX)
        install -m0644 "$src"/firmware/* "$fwtmp/"
        chmod 0755 "$fwtmp"
        mv -Tn -- "$fwtmp" "$installed"
    fi
    [[ ! -L $installed && $(stat -c '%u:%a' "$installed") == 0:755 &&
       $(find "$installed" -mindepth 1 -maxdepth 1 -printf x | wc -c) -eq 3 ]] || exit 65
    for f in "$src"/firmware/*; do
        local target=$installed/${f##*/}
        [[ ! -L $target && $(stat -c '%u:%a' "$target") == 0:644 ]] && cmp "$f" "$target" || exit 65
    done
    recover_incumbent() {
        local rc=$? fw
        trap '' PIPE INT HUP TERM
        trap - EXIT
        set +e
        if [[ -d /sys/module/$driver ]]; then
            [[ -c $incnode ]] || exit 72
            setfacl -b "$incnode" && [[ $(stat -c '%u:%a' "$incnode") == 0:600 ]] || exit 71
            "$src/khb_quiescent" && [[ $(cat "/sys/module/$driver/refcnt") == 0 ]] || exit 72
            rmmod "$driver" || exit 73
        fi
        [[ ! -e $incnode && ! -e /sys/module/$driver ]] || exit 72
        fw=$(firmware)
        if [[ $fw == "$inc.bit.bin" ]]; then
            await_image "$inc" && xmutil unloadapp 0 && await_image "" || exit 74
        elif [[ -n $fw && $fw != "$starter.bit.bin" ]]; then exit 74; fi
        if [[ -z $(firmware) ]]; then await_image "" && xmutil loadapp "$starter" || exit 75; fi
        await_image "$starter" || exit 76
        echo "restored $starter after $phase; workload_rc=$rc" >&8
        exit "$rc"
    }
    trap recover_incumbent EXIT
    trap 'exit 130' INT
    trap 'exit 129' HUP
    trap 'exit 143' TERM
    xmutil unloadapp 0
    await_image ""
    xmutil loadapp "$inc"
    await_image "$inc"
    insmod "$src/khh2.ko" buffer_mib=176
    for _ in {1..20}; do [[ ! -c $incnode ]] || break; sleep .25; done
    [[ -c $incnode && $(stat -c '%u:%a' "$incnode") == 0:600 &&
       $(readlink -f "/sys/class/misc/${incnode##*/}/device/driver/module") == "/sys/module/$driver" ]] || exit 69
    "$src/khb_quiescent"
    setfacl -m u:nobody:rw "$incnode"
    /usr/bin/timeout -k 15 2100 /usr/bin/taskset -c 3 /usr/bin/python3 -I -B "$bundle/bracket.py" "$phase" "$out" 8>&- 9>&- || exit $?
    exit 0
)
