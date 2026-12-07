#!/bin/sh
set -eu
cd "$(dirname "$0")"
cc -std=gnu11 -O2 -Wall -Wextra -Werror -fPIC -shared -pthread provider.c -o "${1:-libprj4_resident.so}"
