#!/bin/sh
set -eu
src=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
include=${1:?"provide the directory containing prj4.h"}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cc -I"$include" -O2 -Werror -Wall -Wextra -Dmain=quiet_main -c "$src/prj4_quiescent.c" -o "$tmp/q.o"
cc -I"$include" -O2 -Werror -Wall -Wextra -Dmain=smoke_main -c "$src/prj4_smoke.c" -o "$tmp/s.o"
cc -I"$include" -O2 -Werror -Wall -Wextra "$src/test_helpers.c" "$tmp/q.o" "$tmp/s.o" \
   -Wl,--wrap=open,--wrap=close,--wrap=read,--wrap=ioctl,--wrap=geteuid -o "$tmp/tests"
"$tmp/tests"
