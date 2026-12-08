#!/usr/bin/env bash
# Invoked through the pinned tini in the reserved container, from its unique work directory.
set -euo pipefail
export LD_PRELOAD=/lib/x86_64-linux-gnu/libudev.so.1
export PATH=/tools/Xilinx/Vivado/2022.2/bin:$PATH
python3() {
    local py=/tools/Xilinx/Vivado/2022.2/tps/lnx64/python-3.8.3
    LD_LIBRARY_PATH="$py/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$py/bin/python3" -B "$@"
}
export -f python3
exec bash stage/build.sh "$1" "$PWD/out"
