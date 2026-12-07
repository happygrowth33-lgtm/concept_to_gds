#!/bin/bash
set -eu
cc --version | head -1
getconf GNU_LIBC_VERSION
sha256sum board_probe.c expf_model.h table.inc
cc -O2 -ffp-contract=off -fno-builtin-expf -o board_probe board_probe.c -lm
nm -D board_probe | grep -E '[[:space:]]U[[:space:]]+expf(@|$)'
ldd ./board_probe
sha256sum ./board_probe "$(ldd ./board_probe | awk '/libm.so.6/{print $3}')"
date -u +%FT%TZ
set +e
/usr/bin/time -f 'elapsed_s=%e user_s=%U sys_s=%S' -o timing.txt timeout 300 taskset -c 2 ./board_probe > result.json
rc=$?
set -e
date -u +%FT%TZ
cat result.json timing.txt
echo "benchmark_exit=$rc"
exit "$rc"
