#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID != 0 ]]; then
    printf 'Run this test with sudo on the KV260.\n' >&2
    exit 1
fi

app=kv260-npu
bench_user=
if (( $# > 0 )); then
    if [[ $1 != --gemma-dot || $# != 3 || ! -x $2 || $2 != /* || ! $3 =~ ^[1-4]$ ]]; then
        echo 'usage: run_board_test.sh [--gemma-dot /absolute/campaign.sh threads]' >&2
        exit 2
    fi
    app=kv260-gemma-dot
    bench=$2
    threads=$3
    bench_user=${SUDO_USER:?launch using sudo from the board benchmark user}
    if [[ $(id -u "$bench_user") == 0 ]]; then
        echo 'The inference process requires an unprivileged benchmark user.' >&2
        exit 2
    fi
fi
previous=k26-starter-kits
region=/proc/device-tree/fpga-full
overlays=/sys/kernel/config/device-tree/overlays
package="/lib/firmware/xilinx/$app"
cd "$(dirname "$0")"

grep -aq 'KV260' /proc/device-tree/model
sha256sum -c SHA256SUMS
exec 9>/run/lock/kv260-pulse-counter.lock
flock -n 9

active_firmware() {
    if [[ -r "$region/firmware-name" ]]; then
        tr -d '\000' < "$region/firmware-name"
    fi
}

wait_for_firmware() {
    local expected=$1
    for ((attempt = 0; attempt < 20; attempt++)); do
        if [[ $(active_firmware) == "$expected" ]]; then
            return 0
        fi
        sleep 0.25
    done
    printf 'Expected FPGA firmware %q, found %q.\n' "$expected" "$(active_firmware)" >&2
    return 1
}

shopt -s nullglob
entries=("$overlays"/*)
saved=$(active_firmware)
case "$saved" in
    "")
        if (( ${#entries[@]} != 0 )); then
            printf 'An unrelated overlay is active.\n' >&2
            exit 1
        fi
        ;;
    "$previous.bit.bin")
        if (( ${#entries[@]} != 1 )) || [[ ${entries[0]} != "$overlays"/"$previous"_image_* ]]; then
            printf 'Unexpected active overlays.\n' >&2
            exit 1
        fi
        ;;
    *)
        printf 'Unexpected active FPGA firmware %q.\n' "$saved" >&2
        exit 1
        ;;
esac

install -d -m 0755 "$package"
install -m 0644 "$app.bit.bin" "$app.dtbo" shell.json "$package/"

restore_firmware() {
    local result=$?
    trap - EXIT
    set +e
    if [[ $(active_firmware) == "$app.bit.bin" ]]; then
        xmutil unloadapp 0
        wait_for_firmware "" || result=1
    fi
    if [[ -n "$saved" && -z $(active_firmware) ]]; then
        xmutil loadapp "$previous"
    fi
    if wait_for_firmware "$saved"; then
        printf 'Previous FPGA configuration restored.\n'
    else
        result=1
    fi
    exit "$result"
}

trap restore_firmware EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
if [[ -n "$saved" ]]; then
    xmutil unloadapp 0
    wait_for_firmware ""
fi
xmutil loadapp "$app"
wait_for_firmware "$app.bit.bin"
grep -qx operating /sys/class/fpga_manager/fpga0/state

printf 'Board %s | kernel %s | FPGA firmware %s | manager %s\n' \
    "$(tr -d '\000' </proc/device-tree/model)" "$(uname -r)" \
    "$(active_firmware)" "$(cat /sys/class/fpga_manager/fpga0/state)"
if [[ -r /sys/kernel/debug/clk/clk_summary ]]; then
    awk '$1 == "pl0_ref" {print "Runtime " $0}' /sys/kernel/debug/clk/clk_summary
fi

for ((attempt = 0; attempt < 20; attempt++)); do
    cmd_chip=
    data_chip=
    for chip in /sys/bus/gpio/devices/gpiochip*; do
        case "$(readlink -f "$chip")" in
            */a0000000.gpio/gpiochip*) cmd_chip="/dev/${chip##*/}" ;;
            */a0010000.gpio/gpiochip*) data_chip="/dev/${chip##*/}" ;;
        esac
    done
    if [[ -n "$cmd_chip" && -n "$data_chip" ]]; then
        if [[ -n "$bench_user" ]]; then
            setfacl -m "u:$bench_user:rw" "$cmd_chip" "$data_chip"
            runuser -u "$bench_user" -- env KV260_DOT_CMD="$cmd_chip" KV260_DOT_DATA="$data_chip" "$bench" "$threads"
        else
            ./test_npu "$cmd_chip" "$data_chip" vectors.txt
        fi
        exit 0
    fi
    sleep 0.25
done
printf 'NPU GPIO chips did not appear.\n' >&2
exit 1
