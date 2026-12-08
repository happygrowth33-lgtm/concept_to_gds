#!/bin/bash
# Unprivileged build and assembly. Board deployment is a separate operation.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
die() { echo "$*" >&2; exit 1; }
(( EUID != 0 )) || die "run as the staging account"
case ${1:-} in
    build) [[ $# == 4 ]] || die "build PRODUCT PRODUCT_SHA NEW_PRIVATE_DIR" ;;
    assemble) [[ $# == 6 ]] || die "assemble PRODUCT PRODUCT_SHA PRIVATE_DIR MODULE_SHA ARENAS" ;;
    *) die "expected build or assemble" ;;
esac
here=$(cd "$(dirname "$0")" && pwd -P)
product=$(cd "$2" && pwd -P)
want=$3
[[ $want =~ ^[0-9a-f]{64}$ ]] || die "invalid independent product digest"
# Check the product before inspecting any archive or compiling any source.
(cd "$product" && printf '%s  SHA256SUMS\n' "$want" | sha256sum -c --strict -)
python3 -I -B - "$here" "$product" <<'PY'
import importlib.util, pathlib, sys, tarfile
here, path = map(pathlib.Path, sys.argv[1:])
spec = importlib.util.spec_from_file_location("ffn4_packager", here/"package.py")
pkg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pkg)
report, runtime = pkg.admit(path)
want = {"physical-receipt.json", "runtime-receipt.json", "runtime.tgz", "driver-source.tgz",
        *(pkg.APP+"/"+f for f in (pkg.APP+".bit.bin", pkg.APP+".dtbo", "shell.json"))}
rows = [r.split("  ", 1) for r in (path/"SHA256SUMS").read_text().splitlines()]
pkg.require(len(rows) == len(want) and {n for h,n in rows} == want, "incorrect reviewed inventory")
for h,n in rows:
    pkg.require((path/n).is_file() and not (path/n).is_symlink() and pkg.sha(path/n) == h,
                "reviewed member mismatch: "+n)
pkg.require(pkg.sha(path/"driver-source.tgz") == runtime["kernel_source"]["sha256"], "driver source mismatch")
with tarfile.open(path/"driver-source.tgz") as f:
    expected = {"Makefile", "gde1_ffn4.c", "gde1_ffn4.h", "geometry.h", "release.h",
                "approval.inc", "command.inc", "staging.inc"}
    rows = f.getmembers()
    pkg.require(len(rows)==len(expected) and all(m.isfile() for m in rows) and
                {m.name for m in rows}==expected, "unexpected driver archive member")
PY
kernel=$(uname -r)
headers=/lib/modules/$kernel/build
[[ $(uname -m) == aarch64 && $(cat "$headers/include/config/kernel.release") == "$kernel" &&
   -s $headers/Module.symvers && -x $headers/scripts/mod/modpost ]] || die "target kernel headers unavailable"
# Defer full model copies and kbuild until package maintenance and benchmark use have finished.
for unit in apt-daily-upgrade.service apt-daily.service; do
    state=$(systemctl show -p ActiveState --value "$unit")
    case $state in inactive|failed) ;; *) die "package maintenance state $unit=$state" ;; esac
done
python3 -I -B - "$here" <<'PY'
import importlib.util, pathlib, sys
path = pathlib.Path(sys.argv[1])/'board_state.py'
spec = importlib.util.spec_from_file_location('board_state',path)
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)
host.require(not host.active_maintenance(), "package maintenance workers active")
PY
# Read the kernel lock table without acquiring the shared board lease.
if [[ -e /run/lock/kv260-pulse-counter.lock ]]; then
    python3 -I -B - <<'PY'
from pathlib import Path
import os
st = os.stat('/run/lock/kv260-pulse-counter.lock')
ident = os.major(st.st_dev), os.minor(st.st_dev), st.st_ino
for row in Path('/proc/locks').read_text().splitlines():
    for field in row.split():
        if field.count(':') == 2:
            a,b,i = field.split(':')
            if (int(a,16),int(b,16),int(i)) == ident:
                raise SystemExit('board lease occupied')
PY
fi
if [[ $1 == build ]]; then
    mkdir -m0700 -- "$4"
fi
work=$(cd "$4" && pwd -P)
[[ $(stat -c '%u:%a' "$work") == "$(id -u):700" ]] || die "private build directory required"
module=$work/driver/gde1_ffn4.ko
if [[ $1 == build ]]; then
    mkdir "$work/driver"
    tar -xf "$product/driver-source.tgz" -C "$work/driver"
    nice -n 19 ionice -c3 taskset -c 3 make -j1 -C "$headers" M="$work/driver" ARCH=arm64 W=1 modules
fi
[[ $(modinfo -F name "$module") == gde1_ffn4 &&
   $(modinfo -F vermagic "$module") == "$kernel "* &&
   $(modinfo -F gd4_geometry "$module") == 482648fbe38d845091225d5c99dda747f7bc29d72afc26e60ddd7846ce6dcadc ]] || die "module identity mismatch"
app=kv260-gemma-resident-ffn4-m4-rl1
bit=$(sha256sum "$product/$app/$app.bit.bin")
modinfo -F gd4_image "$module" | grep -Fx -- "${bit%% *}" >/dev/null || die "module omits reviewed image"
if [[ $1 == build ]]; then
    sha256sum "$module" "$product/driver-source.tgz"
    exit 0
fi
[[ $5 =~ ^[0-9a-f]{64}$ ]] || die "invalid independent module digest"
printf '%s  %s\n' "$5" "$module" | sha256sum -c --strict -
printf '%s  %s\n' 8dc9c21aa643033e103eff8d2d28511b9172cdbf2d1b7ba82edc505fae448418 "$6" | sha256sum -c --strict -
base=$HOME/gemma-kv260
exec nice -n 19 ionice -c3 taskset -c 3 python3 -B "$here/package.py" \
    --product "$product" --product-sha256 "$want" --module "$module" --module-sha256 "$5" \
    --model "$base/model.gguf" --arenas "$6" --client "$base/live-ffn-v1/profiler/affinity_client" \
    --baseline-libs "$base/bulk-v1/khh1" --oracles "$base/bulk-v1" --bracket-base "$base" --out "$work/sealed"
