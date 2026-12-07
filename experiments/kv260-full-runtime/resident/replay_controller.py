"""Replay an independently checked finite host transcript through the real RTL controller."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from runtime import read_deck

p = argparse.ArgumentParser()
for name in ('controller', 'deck', 'trace', 'oracle', 'receipt'):
    p.add_argument('--'+name, type=Path, required=True)
p.add_argument('--workload', required=True)
a = p.parse_args()
deck=read_deck(a.deck / 'deck.json')
rom_hash=deck['rom_sha256']
assert hashlib.sha256((a.deck / 'deck.hex').read_bytes()).hexdigest() == rom_hash
trace = [json.loads(line) for line in a.trace.read_text().splitlines()]
args = trace[-1]
oracle = json.loads(a.oracle.read_text())[a.workload]
for key in ('prompt_ids','output_ids','delivered_hex','eog'):
    if args[key] != oracle[key]:
        raise ValueError('independent oracle failure for '+key)
tokens = [r for r in trace if r.get('command') == 'TOKEN']
begin = [r for r in trace if r.get('command') == 'BEGIN']
assert len(begin) == 1 and begin[0]['epoch'] == 1
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    for name in ('deck.hex','deck.vh'):
        shutil.copyfile(a.deck / name, path / name)
    tb = Path(__file__).with_name('trace_tb.sv').resolve()
    lines = [f"{r['input']} {int(r['gather'])} {r['output'] or 0}" for r in tokens]
    (path/'token-trace.txt').write_text('\n'.join(lines)+'\n')
    subprocess.run(['iverilog','-g2012','-I.', '-s','trace_tb','-o','sim',str(a.controller.resolve()),str(tb)], cwd=tmp, check=True)
    out = subprocess.check_output(['vvp','sim'],cwd=tmp,text=True)
    expected=1 + sum(deck['last_command' if r['gather'] else 'warmup_last_command'] for r in tokens)
    marker=f'PASS real controller positions={len(tokens)} issued={expected} retired={expected} stale=0'
    if marker not in out:
        raise ValueError(out)
r={'workload':a.workload,'evidence':'Icarus RTL controller, arithmetic endpoint return values supplied by independently checked native reference',
   'rtl_sha256':hashlib.sha256(a.controller.read_bytes()).hexdigest(),'rom_sha256':rom_hash,'receipt':marker,
   'source_rows':len(tokens),'physical_token_s':None}
a.receipt.write_text(json.dumps(r,indent=2)+'\n')
print(marker)
