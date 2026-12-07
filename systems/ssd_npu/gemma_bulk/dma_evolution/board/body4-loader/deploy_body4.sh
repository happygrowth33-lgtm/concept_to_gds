#!/bin/bash
# Run only the reviewed, separately hash-pinned root-owned copy from /root.
# Nine trusted digests: bit dtbo shell khh2 khb_quiescent prj4 prj4_quiescent pfl1 pfl1_quiescent.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077

stage() { printf '[body4] %s\n' "$*" >&2; }
stop() { stage "$2"; exit "$1"; }

(( $# == 9 )) || stop 64 "Expected nine SHA256 arguments: bit dtbo shell khh2 khb_quiescent prj4 prj4_quiescent pfl1 pfl1_quiescent"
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
suite=/home/ubuntu/gemma-kv260/dma-evolve-v1
app=kv260-head4-body4-prefill
starter=k26-starter-kits
package=/home/ubuntu/gemma-kv260/dma-evolve-v1/package/$app
fwroot=/lib/firmware/xilinx/$app
region=/proc/device-tree/fpga-full/firmware-name
overlay=/sys/kernel/config/device-tree/overlays
manager=/sys/class/fpga_manager/fpga0/state
devices=(/dev/kv260-hp-bench /dev/kv260-projection4 /dev/kv260-prefill)
modules=(khh2 prj4 pfl1)
helpers=(khb_quiescent prj4_quiescent pfl1_quiescent)

bit_sha=$1

for tool in xmutil flock sha256sum install setfacl getfacl runuser timeout insmod rmmod fdtget python3; do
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
for mod in khh2 prj4 pfl1 khh khb; do
    [[ ! -d /sys/module/$mod ]] || stop 69 "Unexpected preloaded driver $mod"
done
for node in "${devices[@]}"; do [[ ! -e $node ]] || stop 69 "Unexpected candidate device $node"; done

private=$(mktemp -d /root/.kv260-body4.XXXXXXXX)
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
[[ $8 == b4267e91dc01ba8a97b47a8fcbe0db395ff623c4a604114ea68eb75618935a22 &&
   $9 == b72db74e50c8e9dd273053a756650e159e1bc950e37b22d6c96921e4a7e7c3c2 ]] ||
   stop 65 "Expected reviewed A0300000 fifth driver and quiescence helper"
stage "Verifying nine private artifact copies in $private"
copy_check "$package/$app.bit.bin" "$app.bit.bin" "$1"
copy_check "$package/$app.dtbo" "$app.dtbo" "$2"
copy_check "$package/shell.json" shell.json "$3"
copy_check "$bulk/fullhead4/driver/khh2.ko" khh2.ko "$4"
copy_check "$bulk/driver/khb_quiescent" khb_quiescent "$5"
copy_check "$suite/body4/driver/prj4.ko" prj4.ko "$6"
copy_check "$suite/body4/driver/prj4_quiescent" prj4_quiescent "$7"
copy_check "$suite/body4/fifth/driver/pfl1.ko" pfl1.ko "$8"
copy_check "$suite/body4/fifth/driver/pfl1_quiescent" pfl1_quiescent "$9"
chmod 0700 "$private/khb_quiescent" "$private/prj4_quiescent" "$private/pfl1_quiescent"
for required in "$suite/user_body4.sh" "$bulk/fullhead4/user/check_small" "$suite/body4/driver/prj4_smoke" "$suite/runtime-gen1/check_transport" "$base/pfl1_fixtures/vectors/SHA256SUMS" "$suite/body4/fifth/fixtures/qualify.py" "$suite/body4/runtime/libprg_user.so"; do
    [[ -f $required ]] || stop 66 "Missing unprivileged prerequisite $required"
done

check_dtbo() {
    local dt=$private/$app.dtbo path=/fragment@1/__overlay__ n i
    local names=(hp-bench@a0020000 projection4@a0100000 prefill@a0300000)
    local compatibles=(nexus,kv260-hp-bench-1.0 nexus,kv260-projection4-1.0 nexus,kv260-prefill-1.0)
    local ranges=('0 a0020000 0 1000' '0 a0100000 0 80000 0 a0180000 0 80000 0 a0200000 0 80000 0 a0280000 0 80000' '0 a0300000 0 80000')
    [[ $(fdtget -t s "$dt" /fragment@0/__overlay__ firmware-name) == "$app.bit.bin" ]] || return 1
    [[ $(fdtget -t s "$dt" "$path/afi-prefill" compatible) == xlnx,afi-fpga ]] || return 1
    [[ $(fdtget -t u "$dt" "$path/afi-prefill" config-afi) == '4 0 5 0 6 0 7 0 8 0 9 0 10 0 11 0' ]] || return 1
    [[ $(fdtget -t s "$dt" "$path/projection4@a0100000" reg-names) == 'worker0 worker1 worker2 worker3' ]] || return 1
    local fixes
    fixes=$(fdtget -t s "$dt" /__fixups__ zynqmp_clk) || return 1
    for i in 0 1 2; do
        n="$path/${names[$i]}"
        [[ $(fdtget -t s "$dt" "$n" status) == okay &&
           $(fdtget -t s "$dt" "$n" compatible) == "${compatibles[$i]}" &&
           $(fdtget -t x "$dt" "$n" reg) == "${ranges[$i]}" &&
           $(fdtget -t s "$dt" "$n" clock-names) == pl0_ref &&
           $(fdtget -t x "$dt" "$n" clocks) == 'ffffffff 47' &&
           " $fixes " == *" $n:clocks:0 "* ]] || return 1
    done
}

live_afi() {
    python3 -I - <<'AFI'
import json, pathlib, struct
P = pathlib.Path
wanted = tuple(v for p in range(4, 12) for v in (p, 0))
seen = []
for dev in P('/sys/bus/platform/devices').iterdir():
    dt = dev / 'of_node'
    if not dt.exists() or dt.resolve().name != 'afi-prefill':
        continue
    if (dt / 'compatible').read_bytes() != b'xlnx,afi-fpga\0':
        raise SystemExit('wrong live AFI compatible')
    fields = struct.unpack('>16I', (dt / 'config-afi').read_bytes())
    bound = (dev / 'driver').resolve(strict=True)
    if fields != wanted or bound != P('/sys/bus/platform/drivers/afi-fpga').resolve(strict=True):
        raise SystemExit('AFI driver binding or eight width fields mismatch')
    seen.append(str(dt.resolve()))
if len(seen) != 1:
    raise SystemExit('expected one live afi-prefill binding')
print(json.dumps(dict(node=seen[0], driver='afi-fpga', live_dt_fields=wanted)))
AFI
}
check_dtbo || stop 65 "DTBO interface, aperture, clocks or AFI settings mismatch"

ensure_driver() {
    local i=$1 mod=${modules[$1]} node=${devices[$1]}
    if [[ ! -d /sys/module/$mod ]]; then
        stage "Loading verified $mod"
        case "$mod" in
            khh2) insmod "$private/$mod.ko" buffer_mib=176 || return 1 ;;
            prj4) insmod "$private/$mod.ko" || return 1 ;;
            pfl1) insmod "$private/$mod.ko" prg_image=1 buffer_mib=64 || return 1 ;;
            *) return 1 ;;
        esac
    fi
    case "$mod" in
        khh2) [[ $(cat "/sys/module/$mod/parameters/buffer_mib") == 176 ]] || return 1 ;;
        pfl1) [[ $(cat "/sys/module/$mod/parameters/buffer_mib") == 64 &&
                 $(cat "/sys/module/$mod/parameters/prg_image") == Y ]] || return 1 ;;
    esac
    local link=/sys/class/misc/${node##*/}/device/driver/module
    for _ in {1..20}; do
        [[ -c $node && $(readlink -f -- "$link") == "/sys/module/$mod" ]] && return 0
        sleep 0.25
    done
    stage "Missing device $node or unexpected driver binding for $mod"
    return 1
}
all_idle() {
    local i refs ok=0
    for i in 0 1 2; do
        stage "Checking exclusive ${modules[$i]} open, PL clock, and DMA idle"
        local result
        if result=$(timeout -k 1 5 "$private/${helpers[$i]}"); then
            printf '%s\n' "$result" >&2
            if ! python3 -I -c 'import json,sys; d=json.loads(sys.argv[1]); sys.exit(0 if d.get("pl0_ref_hz",0)>0 and d.get("quiescent",d.get("driver_quiescent"))==1 and d.get("pending",d.get("pending_mask"))==0 and (all((x&1)==0 for x in d["status"]) if isinstance(d["status"],list) else (d["status"]&1)==0) else 1)' "$result"; then ok=1; fi
        else
            stage "Missing binding, busy owner, timeout or uncertain status for ${modules[$i]}"
            ok=1
        fi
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
        if ! acl=$(getfacl -cp -- "$node") || grep -q '^user:ubuntu:' <<<"$acl"; then failed=1; fi
    done
    return "$failed"
}
rollback_body() (
    local rc=$1 i missing=0 observed
    stage "Starting rollback after workload/deployment exit $rc"
    if ! revoke_grants; then stop 71 "Could not revoke all device grants, retaining image"; fi
    observed=$(read_fw)
    if [[ $observed == "$app.bit.bin" ]]; then
        await_image "$app" || stop 72 "Candidate overlay state uncertain, retaining image"
        # Complete a signal-interrupted probe so all three independent DMA guards can run.
        for i in 0 1 2; do ensure_driver "$i" || missing=1; done
        (( missing == 0 )) || stop 72 "Cannot attest all three devices, retaining candidate and drivers"
        all_idle || stop 72 "Exclusive idle not proved on all three devices, retaining candidate and drivers"
        for i in 2 1 0; do
            rmmod "${modules[$i]}" || stop 73 "Could not unload ${modules[$i]}, retaining image"
        done
        xmutil unloadapp 0 || stop 74 "Candidate unload failed"
        await_image "" || stop 74 "Candidate did not unload cleanly"
    elif [[ -n $observed && $observed != "$starter.bit.bin" ]]; then
        stop 74 "Unexpected firmware $observed, refusing reconfiguration"
    fi
    for i in 0 1 2; do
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
if [[ ! -e $fwroot ]]; then
    tmpfw=$(mktemp -d /lib/firmware/xilinx/.kv260-body4.XXXXXXXX)
    install -m 0644 "$private/$app.bit.bin" "$private/$app.dtbo" "$private/shell.json" "$tmpfw/"
    chmod 0755 "$tmpfw"
    mv -Tn -- "$tmpfw" "$fwroot"
fi
[[ -d $fwroot && ! -L $fwroot && $(stat -c '%u:%a' "$fwroot") == 0:755 ]] ||
    stop 77 "Unexpected firmware package permissions"
[[ $(find "$fwroot" -mindepth 1 -maxdepth 1 -printf x | wc -c) == 3 ]] ||
    stop 65 "Unexpected file in candidate firmware directory"
for item in "$app.bit.bin" "$app.dtbo" shell.json; do
    [[ -f $fwroot/$item && ! -L $fwroot/$item &&
       $(stat -c '%u:%a' "$fwroot/$item") == 0:644 ]] && cmp -s -- "$fwroot/$item" "$private/$item" ||
       stop 65 "Installed package differs from verified input: $item"
done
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
live_afi > "$private/afi.json" || stop 69 "Cannot attest live AFI settings and binding"
for i in 0 1 2; do ensure_driver "$i"; done
all_idle || stop 72 "Initial exclusive idle check failed"
for node in "${devices[@]}"; do
    [[ $(stat -c '%u:%a' "$node") == 0:600 ]] || stop 77 "Expected root-only candidate node $node"
    setfacl -m u:ubuntu:rw -- "$node"
done
stage "Checking each physical head lane, BODY4 DMA writer, and fifth prefill path as ubuntu"
unprivileged() { timeout -k 5 60 runuser -u ubuntu -- "$@" 8>&- 9>&-; }
unprivileged "$bulk/fullhead4/user/check_small" >"$private/head-fixture.jsonl"
unprivileged "$suite/body4/driver/prj4_smoke" >"$private/body-fixture.jsonl"
unprivileged /bin/bash -c 'cd "$1" && sha256sum -c SHA256SUMS' -- "$base/pfl1_fixtures/vectors" >"$private/fifth-vectors.log"
unprivileged "$suite/runtime-gen1/check_transport" "$base/pfl1_fixtures/vectors" >"$private/fifth-fixture.jsonl"
unprivileged python3 -I "$suite/body4/fifth/fixtures/qualify.py" "$suite/body4/runtime/libprg_user.so" "$suite/body4/fifth/fixtures" >"$private/fifth-projection.jsonl"
all_idle || stop 72 "Fixtures did not release all three devices"
stage "Executing unprivileged full-system workload"
timeout -k 15 1500 runuser -u ubuntu -- /bin/bash "$suite/user_body4.sh" "$bit_sha" 8>&- 9>&-
