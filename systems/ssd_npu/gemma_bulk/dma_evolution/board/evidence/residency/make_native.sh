#!/bin/bash
set -euo pipefail
cc -O2 -Wall -Wextra -Werror -fno-builtin-memcpy cma_probe.c -o cma_probe
sha256sum cma_probe cma_probe.c
