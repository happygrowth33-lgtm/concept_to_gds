"""Exercise the candidate's exact EXIT trap in Bash with synthetic board state."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import tempfile

out = Path(__file__).resolve().parent
source = (out.parent / 'board/deploy_combo.sh').read_text()
trap_start = source.index('restore() {')
start = source.find('rollback_body() (')
restore = source[trap_start if start < 0 else start:source.index('\n}\n',trap_start)+3]
prefix = """
set -eu
private="$T"
exec 8>"$private/rollback.log"
app=kv260-head-prefill; starter=k26-starter-kits
devices=("$T/head" "$T/prefill")
modules=(khh pfl1)
read_fw() { cat "$T/fw"; }
event() { echo "$*" >>"$T/events"; }
stage() { :; }
stop() { event "stop $1"; exit "$1"; }
revoke_grants() { event revoke; [[ $INJECT != revoke ]]; }
await_image() {
    local expected=""
    [[ -z "$1" ]] || expected="$1.bit.bin"
    [[ $(read_fw) == "$expected" && $INJECT != identity ]]
}
ensure_driver() { event "ensure $1"; [[ $INJECT != "ensure$1" ]]; }
both_idle() { event idle; [[ $INJECT != busy ]]; }
rmmod() { event "rmmod $1"; [[ $INJECT != "rmmod$1" ]]; }
xmutil() {
    event "$*"
    case "$1" in
        unloadapp) : > "$T/fw";;
        loadapp) echo "$2.bit.bin" > "$T/fw";;
        *) return 19;;
    esac
}
"""
cases = [
    ('success','kv260-head-prefill.bit.bin','','0',0,'starter'),
    ('failed-workload','kv260-head-prefill.bit.bin','','39',39,'starter'),
    ('interrupt','kv260-head-prefill.bit.bin','','130',130,'starter'),
    ('terminate','kv260-head-prefill.bit.bin','','143',143,'starter'),
    ('hangup','kv260-head-prefill.bit.bin','','129',129,'starter'),
    ('before-candidate-load','','','1',1,'starter'),
    ('already-starter','k26-starter-kits.bit.bin','','1',1,'starter'),
    ('busy','kv260-head-prefill.bit.bin','busy','1',72,'unchanged'),
    ('unbound-prefill','kv260-head-prefill.bit.bin','ensure1','1',72,'unchanged'),
    ('revoke-failure','kv260-head-prefill.bit.bin','revoke','1',71,'unchanged'),
    ('remove-refused','kv260-head-prefill.bit.bin','rmmodpfl1','1',73,'unchanged'),
    ('uncertain-identity','kv260-head-prefill.bit.bin','identity','1',72,'unchanged'),
    ('unexpected-image','other.bit.bin','','1',74,'unchanged'),
]
results = []
for label,initial,inject,rc,expected,disposition in cases:
    with tempfile.TemporaryDirectory() as t:
        d=Path(t)
        (d/'fw').write_text(initial)
        proc=subprocess.run(['bash','-c',prefix+restore+'\ntrap restore EXIT\nexit "$RC"\n'],env=dict(os.environ,T=t,INJECT=inject,RC=rc),capture_output=True,text=True)
        events=(d/'events').read_text().splitlines()
        final=(d/'fw').read_text().strip()
        assert proc.returncode==expected,(label,proc.returncode,events,proc.stderr)
        assert final==('k26-starter-kits.bit.bin' if disposition=='starter' else initial),(label,final)
        if 'unloadapp 0' in events:
            assert events[:7]==['revoke','ensure 0','ensure 1','idle','rmmod pfl1','rmmod khh','unloadapp 0']
        if disposition=='unchanged':
            assert 'unloadapp 0' not in events and 'loadapp k26-starter-kits' not in events
        results.append(dict(case=label,exit=proc.returncode,events=events,final_image=final))
report=dict(wrapper_sha256=hashlib.sha256(source.encode()).hexdigest(),scope='Mock EXIT wrapper called with representative signal exit codes. No hardware, live signals or real kernel unbind.',cases=results)
(out/'restore-mock.json').write_text(json.dumps(report,indent=2)+'\n')
print(f'PASS {len(results)} mocked restore cases')
