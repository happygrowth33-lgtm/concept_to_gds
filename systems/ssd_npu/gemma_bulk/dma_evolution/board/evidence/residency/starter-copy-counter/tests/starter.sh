#!/bin/sh
set -eu
test "$#" = 1
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
model=$(realpath -- "$1")
printf '%s  %s\n' e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881 "$model" | sha256sum -c - >&2
cc -O2 -Wall -Wextra -Werror "$root/starter.c" -o "$tmp/preflight"
"$tmp/preflight" "$model"
