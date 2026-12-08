#!/usr/bin/env python3
"""Re-freeze committed M4 inputs, compare to independent replay inputs and exercise rejection paths."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
physical = here.parent
campaign = physical.parent
name = 'resident-ffn4-rope-m4-img03'
package = campaign/'resident-ffn4-rope-m4-readline-physical/designs/gemma_decoder/fpga/kv260'
stage = physical/(name+'-stage')
archive = physical/(name+'-stage.tar')
manifest = json.loads((stage/'source-manifest.json').read_text())
fixed = '0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec'
source = 'cb952992c6248db7253c5cc91efaf6c4eefbde1d'
hardware = '692b0fa99a6774530a119c5d3be207e87f4090b2'
if not __debug__:
    raise RuntimeError('run with assertions enabled')

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def run(*args, ok=True):
    proc = subprocess.run(args, cwd=package, text=True, capture_output=True)
    if ok != (proc.returncode == 0):
        raise RuntimeError(proc.stdout+proc.stderr)
    return proc.stdout+proc.stderr

assert manifest['source_commit'] == source and manifest['m4']['hardware_commit'] == hardware
assert sha(archive) == fixed
independent = campaign/'hp0-readline-r19-run/manifest.json'
replay = json.loads(independent.read_bytes())
other = campaign/'hp0-readline-r19-run/24-12/native/source-manifest.json'
assert sha(other) == replay['source_manifest_sha256']
assert hardware == replay['source_revision']
assert replay['deck_sha256'] == manifest['rom_files']['deck.hex']
inputs=json.loads(other.read_bytes())
assert inputs['defines'] == manifest['defines']
matched={}
for src,digest in inputs['hashes'].items():
    basename=Path(src).name
    options=[*stage.glob('rtl/*_'+basename),*stage.glob('include/'+basename),*stage.glob('memory/'+basename)]
    equivalents=[p for p in options if sha(p)==digest]
    assert len(equivalents)==1,src
    matched[str(equivalents[0].relative_to(stage))]=digest
assert len(inputs['hashes'])==replay['verified_manifest_entries']==78
assert len(matched)==77  # two identical ffn_numeric.svh paths are staged once
old = physical/'resident-ffn4-rope-m4-img02-stage'
def groups(path):
    return {p.relative_to(path).as_posix(): sha(p)
            for group in ('rtl','include','memory') for p in (path/group).iterdir() if p.is_file()}
before, after = groups(old), groups(stage)
assert before.keys() == after.keys()
changed = sorted(n for n in after if before[n] != after[n])
assert {Path(n).name.split('_',1)[-1] for n in changed} == {
    'gemma_decoder.v','gemma_decoder_kv260.sv','gemma_decoder_system.sv','gemma_tensor_axi.sv'}
assert all(n in matched for n in changed)
for n in ('deck.json','board-ports.json','board-ports.txt','bd.tcl','build.tcl','build.sh','ports.tcl','resident.dts','package.sh'):
    assert sha(old/n) == sha(stage/n), n

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory).resolve()
    rerun = root/'copy-stage'
    run(sys.executable, '-B', 'freeze.py', '--source', source, str(rerun))
    assert sha(rerun.with_suffix('.tar')) == fixed
    failed = run(sys.executable,'-B','freeze.py','--source',manifest['physical']['previous_image_commit'],str(root/'old'),ok=False)
    assert 'does not contain baseline '+hardware in failed
    assert not (root/'old').exists() and not (root/'old.tar').exists()
    assert 'FileExistsError' in run(sys.executable,'-B','freeze.py','--source',source,str(rerun),ok=False)
    output = root/name
    test_stage = root/(name+'-stage')
    rerun.rename(test_stage)
    rerun.with_suffix('.tar').rename(test_stage.with_suffix('.tar'))
    # Never allow these negative scenarios to access Lima. The shim logs every call,
    # models an active Vivado and rejects commands with side effects.
    shim = root/'bin'
    shim.mkdir()
    guestlog = root/'guest.log'
    wrappers = {
        'limactl': '#!/bin/sh\necho "$*" >> "$M4_GUEST_LOG"\n'
            'case "$*" in "shell vivado-kv260 -- ps -eo stat=,comm=") '
            'if [ "$M4_GUEST_STATE" = busy ]; then echo "Sl vivado"; else exit 33; fi;; *) exit 52;; esac\n',
        'sleep': '#!/bin/sh\nexit 43\n'
    }
    for tool,script in wrappers.items():
        (shim/tool).write_text(script)
        (shim/tool).chmod(0o755)
    def test_queue(pid, stage_arg, sha_arg, dest, state='busy'):
        env = dict(os.environ, PATH=str(shim)+':'+os.environ['PATH'],
                   M4_GUEST_LOG=str(guestlog), M4_GUEST_STATE=state)
        result = subprocess.run(['/bin/bash', str(test_stage/'queue-m4.sh'), str(pid), str(stage_arg),
            sha_arg, str(dest)], cwd=package, env=env, capture_output=True, text=True, timeout=15)
        assert result.returncode != 0
        return result.stdout+result.stderr
    scenarios = {}
    # Use a live predecessor throughout mutations. If an early gate is broken,
    # even this test can touch only our local fake guest.
    live = os.getpid()
    scenarios['invalid_digest'] = test_queue(live,test_stage,'0'*64,output)
    assert 'archive digest mismatch' in scenarios['invalid_digest']
    archive_input=test_stage.with_suffix('.tar')
    original_archive=archive_input.read_bytes()
    archive_input.write_bytes(original_archive+b'x')
    scenarios['altered_archive'] = test_queue(live,test_stage,fixed,output)
    assert 'archive digest mismatch' in scenarios['altered_archive']
    archive_input.write_bytes(original_archive)
    rom = test_stage/'memory/deck.hex'
    contents = rom.read_bytes()
    rom.write_text('0000\n')
    scenarios['altered_stage'] = test_queue(live,test_stage,fixed,output)
    assert 'staged source digest mismatch' in scenarios['altered_stage']
    rom.write_bytes(contents)
    traversal = str(shim)+'/../'+name
    scenarios['path_traversal'] = test_queue(live,traversal+'-stage',fixed,traversal)
    assert 'non-canonical or existing output' in scenarios['path_traversal']
    scenarios['live_predecessor'] = test_queue(live,test_stage,fixed,output)
    assert 'QUEUED ' in scenarios['live_predecessor'] and 'PREDECESSOR_EXIT' not in scenarios['live_predecessor']
    assert not output.exists() and not guestlog.exists()
    for state in ('busy','unreachable'):
        scenarios[state+'_guest'] = test_queue(2147483647,test_stage,fixed,output,state)
        assert 'PREDECESSOR_EXIT' in scenarios[state+'_guest']
        assert guestlog.read_text().splitlines()==['shell vivado-kv260 -- ps -eo stat=,comm=']
        assert (output/'job.log').read_text().startswith('QUEUED') and 'LAUNCH' not in (output/'job.log').read_text()
        output.rename(root/('isolated-'+state+'-queue'))
        guestlog.unlink()
    # Redact temporary paths and process IDs in the durable receipt.
    for key in scenarios:
        scenarios[key]=scenarios[key].replace(str(root),'$TEMP').replace('ahead='+str(live),'ahead=$ACTIVE_PID')
print(json.dumps({'source_commit':source,'m4_hardware_commit':hardware,'repeated_archive_sha256':fixed,
      'independent_replay_source_proof_sha256':sha(independent),'matches_r19_input_count':len(inputs['hashes']),'unique_staged_replay_inputs':len(matched),'matches_replay_inputs':{n:matched[n] for n in changed},
      'staged_rtl_include_memory_files':len(after),'changed_relative_to_img02':changed,
      'identical_to_control':'all other RTL, includes, ROMs, BD, clocks, top wrapper, firmware overlay and build constraints',
      'negative_tests':['older physical Git revision rejected','existing output rejected'], 'isolated_queue_controls':scenarios,
      'source_smoke':json.loads((here/'smoke.json').read_text())},indent=2))
