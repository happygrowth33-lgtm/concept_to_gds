"""Run the two frozen prompts through the four-port ROM and replay the transcripts on the real scheduler RTL.

Numerics come from the native CPU model (descriptor-model backend). What this adds for the
four-port package is that the finite host loop walks the pinned ROM to the pinned token IDs
and bytes, and that the scheduler at the pinned hardware commit issues and retires exactly
the ROM's commands for those transcripts. It says nothing about FPGA arithmetic.
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import rom
from runtime import GEOMETRY, HW, PROFILE, ROM, require

HERE = Path(__file__).resolve().parent
SCHEDULER = ('designs/gemma_decoder/rtl/gemma_decoder.v',
             '906b4c52c029dd74852f5f003e2e10afc282244c46a7a94fbbde8b801a75e526')

p = argparse.ArgumentParser(description=__doc__)
for name in ('model', 'library', 'prompts', 'output', 'receipt'):
    p.add_argument('--'+name, type=Path, required=True)
a = p.parse_args()
a.output.mkdir(parents=True)
deck = rom.emit(a.output/'deck')
# Token IDs and bytes the HP2 package already matched against the native greedy reference.
oracle = {r['workload']: r for r in json.loads((HERE.parent/'resident/native-profile-replay.json').read_text())['runs']}
prompts = json.loads(a.prompts.read_text())
controller = subprocess.check_output(['git', 'show', f"{HW['source_commit']}:{SCHEDULER[0]}"], cwd=HERE)
require(hashlib.sha256(controller).hexdigest() == SCHEDULER[1], 'scheduler RTL differs from the pinned source')
runs = []
for name in ('short', 'storage'):
    trace = a.output/(name+'.jsonl')
    with (a.output/(name+'.stderr')).open('x') as err:
        r = subprocess.run([sys.executable, HERE/'runtime.py', '--backend', 'descriptor-model', '--model', a.model,
                            '--library', a.library, '--trace', trace, '--prompt', prompts[name],
                            '--deck', a.output/'deck/deck.json'], stdout=subprocess.PIPE, stderr=err, text=True, check=True)
    got = json.loads(r.stdout)
    require(all(got[k] == oracle[name][k] for k in ('prompt_ids', 'output_ids', 'delivered_hex')),
            'token or byte mismatch against the native greedy reference')
    rows = [json.loads(line) for line in trace.read_text().splitlines()]
    tokens = [x for x in rows if x.get('command') == 'TOKEN']
    require(rows[0]['rom_sha256'] == ROM['sha256'] and rows[0]['geometry_sha256'] == GEOMETRY and
            all(x['rom_last_pc'] == (HW['gather_retire'] if x['gather'] else HW['warmup_retire']) for x in tokens),
            'transcript was not produced from the pinned ROM')
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        for item in ('deck.hex', 'deck.vh'):
            shutil.copyfile(a.output/'deck'/item, tmp/item)
        (tmp/'controller.v').write_bytes(controller)
        (tmp/'token-trace.txt').write_text(''.join(f"{x['input']} {int(x['gather'])} {x['output'] or 0}\n" for x in tokens))
        subprocess.run(['iverilog', '-g2012', '-I.', '-s', 'trace_tb', '-o', 'sim', 'controller.v',
                        str(HERE.parent/'resident/trace_tb.sv')], cwd=tmp, check=True)
        out = subprocess.check_output(['vvp', 'sim'], cwd=tmp, text=True)
    expected = 1+sum(HW['gather_retire'] if x['gather'] else HW['warmup_retire'] for x in tokens)
    marker = f'PASS real controller positions={len(tokens)} issued={expected} retired={expected} stale=0'
    require(marker in out, out)
    runs.append({'workload': name, 'prompt_ids': got['prompt_ids'], 'output_ids': got['output_ids'],
                 'delivered_hex': got['delivered_hex'], 'matches_native_greedy_reference': True,
                 'trace_sha256': hashlib.sha256(trace.read_bytes()).hexdigest(), 'scheduler_receipt': marker,
                 'positions': len(tokens), 'physical_token_s': None})
receipt = {'package': PROFILE['package'], 'geometry_sha256': GEOMETRY, 'rom_sha256': ROM['sha256'],
           'profile_id': hex(HW['profile_id']), 'compiled_ops': len(deck['ops']),
           'scheduler_rtl': {'commit': HW['source_commit'], 'path': SCHEDULER[0], 'sha256': SCHEDULER[1]},
           'evidence': 'native CPU numerics walking the four-port ROM; Icarus replay of the scheduler RTL with endpoint '
                       'results supplied from that reference. No FPGA arithmetic and no physical token.',
           'runs': runs}
a.receipt.write_text(json.dumps(receipt, indent=2)+'\n')
print(json.dumps({**{k: v for k, v in receipt.items() if k != 'runs'},
                  'runs': [{k: r[k] for k in ('workload', 'positions', 'scheduler_receipt')} for r in runs]}, indent=2))
