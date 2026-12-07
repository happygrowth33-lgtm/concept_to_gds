#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
model=${1:?GGUF path}
manifest=${2:?manifest path}
index=${3:?index path}
trace=${4:?trace path}
cc -std=gnu11 -O2 -Wall -Wextra -Werror -Wno-unused-parameter -DSPN_TEST -fPIC -shared -Igenerated \
   spn_provider.c tests/mock.c -pthread -o release/libspn_mock.so
for spec in 64:gguf 102:packed 64:demand; do
  mib=${spec%:*}
  source=${spec#*:}
  MOCK_SPN_MIB=$mib python3 tests/replay.py "$model" "$manifest" "$index" "$trace" "$source" \
    >"evidence/$source.json" 2>"evidence/$source.log"
done
