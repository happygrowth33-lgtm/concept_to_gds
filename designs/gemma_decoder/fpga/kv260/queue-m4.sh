#!/usr/bin/env bash
# Queue one immutable M4 input behind the active physical job on the shared host.
set -euo pipefail
fail() { echo "M4 queue rejected: $*" >&2; exit 2; }
[[ $# == 4 ]] || fail 'usage: queue-m4.sh AHEAD_PID STAGE ARCHIVE_SHA256 ABSOLUTE_OUTPUT'
ahead=$1
stage=$2
digest=$3
output=$4
[[ $ahead =~ ^[1-9][0-9]*$ && $digest =~ ^[a-f0-9]{64}$ ]] || fail 'invalid predecessor or SHA-256'
[[ $output = /*/resident-ffn4-rope-m4-img02 && $stage == "$output-stage" ]] || fail 'wrong run or stage path'
parent=$(cd -P "$(dirname "$output")" && pwd -P) || fail 'missing output parent'
[[ $output == "$parent/resident-ffn4-rope-m4-img02" && ! -e $output && ! -L $output ]] || fail 'non-canonical or existing output'
[[ -d $stage && ! -L $stage && -f $stage.tar && ! -L $stage.tar ]] || fail 'missing or linked stage/archive'

verify_stage() {
    local actual
    actual=$(shasum -a 256 "$stage.tar" | cut -d' ' -f1) || fail 'could not hash archive'
    [[ $actual == "$digest" ]] || fail 'archive digest mismatch'
    # Verify the host-side runner and manifest against the independently pinned archive.
    for file in SHA256SUMS queue-m4.sh run-lima.sh; do
        tar -xf "$stage.tar" -O "$file" | cmp - "$stage/$file" || fail "staged $file differs from archive"
    done
    (cd "$stage" && shasum -a 256 -c SHA256SUMS >/dev/null) || fail 'staged source digest mismatch'
}
verify_stage
echo "QUEUED $(date -u +%FT%TZ) controller=$$ ahead=$ahead archive=$digest"
while kill -0 "$ahead" 2>/dev/null; do sleep 30 || exit 1; done
verify_stage
echo "PREDECESSOR_EXIT $(date -u +%FT%TZ) entering guest idle gate"
exec bash "$stage/run-lima.sh" "$stage" "$output" "$digest"
