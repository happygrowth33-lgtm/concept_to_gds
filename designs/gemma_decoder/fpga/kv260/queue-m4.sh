#!/usr/bin/env bash
# Host-only controller for the dedicated physical slot.
set -euo pipefail
[[ $# == 4 ]] || { echo 'usage: queue-m4.sh AHEAD_PID STAGE ARCHIVE_SHA256 ABSOLUTE_OUTPUT' >&2; exit 2; }
ahead=$1
stage=$2
digest=$3
output=$4
[[ $ahead =~ ^[1-9][0-9]*$ && $digest =~ ^[a-f0-9]{64}$ && $output = /*/resident-ffn4-rope-m4-img01 ]]
[[ ! -e $output && $stage = "$output-stage" ]]
verify_stage() {
    local actual
    actual=$(shasum -a 256 "$stage.tar" | cut -d' ' -f1)
    [[ $actual == "$digest" ]]
    (cd "$stage" && shasum -a 256 --check SHA256SUMS >/dev/null)
    # The host-side controller/runner must be identical to the archived source.
    for file in SHA256SUMS queue-m4.sh run-lima.sh; do
        tar -xf "$stage.tar" -O "$file" | cmp - "$stage/$file"
    done
}
verify_stage
echo "QUEUED $(date -u +%FT%TZ) controller=$$ ahead=$ahead archive=$digest"
while kill -0 "$ahead" 2>/dev/null; do sleep 30; done
verify_stage
echo "PREDECESSOR_EXIT $(date -u +%FT%TZ) entering guest idle gate"
exec bash "$stage/run-lima.sh" "$stage" "$output"
