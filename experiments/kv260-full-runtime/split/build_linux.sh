#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p release evidence
make -s -j1 -C "/lib/modules/$(uname -r)/build" M="$PWD/driver" W=1 modules
cc -std=gnu11 -O2 -Wall -Wextra -Werror -fPIC -shared -Igenerated spn_provider.c -pthread -o release/libfc_spn.so
python3 generated/build_backend.py /var/tmp/pfl1-live-sw-1208/work "$PWD/release"
cp driver/spn1.ko release/
file release/{spn1.ko,libfc_spn.so,libggml-cpu.so}
sha256sum release/{spn1.ko,libfc_spn.so,libggml-cpu.so}
