"""Compare committed native graph baselines with finite delivery and actual controller handshakes."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from runtime import read_deck

p=argparse.ArgumentParser()
for name in ('model','library','oracle','prompts','deck','controller','output','receipt'):
    p.add_argument('--'+name,type=Path,required=True)
a=p.parse_args()
a.output.mkdir(exist_ok=True,parents=True)
here=Path(__file__).resolve().parent
deck=read_deck(a.deck/'deck.json')
oracle=json.loads(a.oracle.read_text())
prompts=json.loads(a.prompts.read_text())
runs=[]
for name in ('short','storage'):
    trace=a.output/(name+'.jsonl')
    with (a.output/(name+'.stderr')).open('x') as err:
        r=subprocess.run([sys.executable,here/'runtime.py','--backend','descriptor-model','--model',a.model,
            '--library',a.library,'--trace',trace,'--prompt',prompts[name],'--deck',a.deck/'deck.json'],
            capture_output=False,stdout=subprocess.PIPE,stderr=err,text=True,check=True)
    got=json.loads(r.stdout)
    if not all(got[k]==oracle[name][k] for k in ['prompt_ids','output_ids','delivered_hex','eog']):
        raise ValueError('native token or byte mismatch')
    controller_receipt=a.output/(name+'-rtl.json')
    subprocess.run([sys.executable,here/'replay_controller.py','--controller',a.controller,'--deck',a.deck,
        '--trace',trace,'--oracle',a.oracle,'--workload',name,'--receipt',controller_receipt],check=True)
    runs.append({**json.loads(controller_receipt.read_text()),
        'prompt_ids':got['prompt_ids'],'output_ids':got['output_ids'],'delivered_hex':got['delivered_hex'],
        'trace_sha256':hashlib.sha256(trace.read_bytes()).hexdigest(),'matches_native_greedy_reference':True})
a.receipt.write_text(json.dumps({'profile_id':hex(deck['profile_id']),'compiled_ops':len(deck['ops']),
    'warm_ops':deck['warmup_last_command'],'gather_ops':deck['last_command'],'runs':runs},indent=2)+'\n')
