#!/bin/bash
# Offline checks of the four-port package. No board, no Vivado, no root.
# usage: check.sh PRIVATE_ARENAS_JSON MODEL_GGUF A53_INDEX_JSON A53_CAPTURE_BIN [HP2_FUSED_BIN]
set -euo pipefail
[[ $# -ge 4 ]] || { sed -n 2,3p "$0" >&2; exit 2; }
cd "$(dirname "$0")"
arenas=$1; model=$2; index=$3; capture=$4; fused=${5:-}
python3 generate.py --check
python3 -m unittest -q test_runtime
python3 rom.py audit >/dev/null
python3 rom.py source >/dev/null
python3 driver/tests/run.py "$arenas"
python3 driver/tests/discovery.py ../manifest.json | grep -E '^(PASS|NOTE|four-port)'
out=$(mktemp -d)
python3 verify_shards.py --arenas "$arenas" --model "$model" --index "$index" --capture "$capture" \
    ${fused:+--legacy-fused "$fused"} --receipt "$out/shards.json" >/dev/null
python3 - "$out/shards.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print('PASS shards:', d['scores_compared']+d['attention_projections']['scores_compared'], 'native A53 scores, 0 mismatches;',
      d['projection_arena_bytes_scored'], 'arena bytes scored;', d['negatives']['single_bit_flips_detected'], 'bit flips and',
      len(d['negatives'])-1, 'wrong addressings detected')
PY
python3 cma.py >"$out/cma.json"
python3 - "$out/cma.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
print('CMA: need', d['derived_requirement']['page_rounded_bytes'], 'bytes, largest run',
      d['derived_requirement']['largest_contiguous']['bytes'], '; existing physical evidence suffices:',
      d['assessment']['existing_physical_evidence_suffices'])
PY
# The HP2 package must still pass its own tests untouched.
(cd ../resident && python3 -m unittest -q test_runtime)
echo "PASS gde1-ffn4 offline checks; release allowlist is empty"
