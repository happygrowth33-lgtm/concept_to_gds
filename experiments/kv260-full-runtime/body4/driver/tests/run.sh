#!/bin/sh
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# Darwin host only needs fixed-width UAPI scalars and the ioctl macro definitions.
if test "$(uname)" = Darwin; then
    mkdir "$tmp/linux"
    cat >"$tmp/linux/types.h" <<'HDR'
#include <stdint.h>
typedef uint32_t __u32;
#define __aligned_u64 uint64_t __attribute__((aligned(8)))
HDR
    echo '#include <sys/ioctl.h>' > "$tmp/linux/ioctl.h"
fi
cc -std=gnu11 -O2 -g -Wall -Wextra -Werror -Wno-unused-parameter -fsanitize=address,undefined -I"$tmp" mock.c -o "$tmp/test"
"$tmp/test"
