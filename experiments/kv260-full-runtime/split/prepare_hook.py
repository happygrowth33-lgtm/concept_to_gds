"""Stage the frozen backend builder and SPN-aware hook into a fresh source directory."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

here = Path(__file__).resolve().parent

BASE = "6c184e4214b425832a36b926d08b5c8d0b4c2fad"

def frozen(name):
    return subprocess.check_output(['git','-C',str(here),'show',
        f'{BASE}:experiments/kv260-full-runtime/{name}'])

def replace_once(s, before, after):
    assert s.count(before) == 1, before
    return s.replace(before, after)

def main(dest):
    dest.mkdir(parents=True, exist_ok=True)
    for name in ('build_backend.py','fixed_model.h','projection_iface.h','sample_oracle.h'):
        (dest/name).write_bytes(frozen(name))
    hook = frozen('projection_hook.inc').decode()
    hook = replace_once(hook, 'if (!model && strcmp(mode,"prg"))', 'int split=!strcmp(mode,"spn");\n    if (!model && !split && strcmp(mode,"prg"))')
    hook = replace_once(hook, 'if(!model && !submit)', '''typedef int (*spn_fn)(const char*,const uint8_t*,const uint8_t*,unsigned,unsigned,unsigned,int64_t*,struct fc_stats*);
    spn_fn spn=split?(spn_fn)dlsym(RTLD_DEFAULT,"fc_submit_projection_spn"):NULL;
    if(split && !spn) fc_abort("spn_provider_missing");
    if(!model && !split && !submit)''')
    hook = replace_once(hook, 'if(submit(weight,fc_act,blocks,rows,bt,fc_scores,&st) ||', 'if((split ? spn(w->name,weight,fc_act,blocks,rows,bt,fc_scores,&st) :\n                    submit(weight,fc_act,blocks,rows,bt,fc_scores,&st)) ||')
    hook = replace_once(hook, 'model?"software_q40":"physical_prg"', 'model?"software_q40":split?"physical_spn":"physical_prg"')
    (dest/'projection_hook.inc').write_text(hook)
    manifest=json.loads(frozen('manifest.json'))
    tensors=[t for t in manifest['tensors'] if t['segment']=='projections']
    assert len(tensors)==126 and sum(t['length'] for t in tensors)==106536960
    with (dest/'spn_catalog.inc').open('w') as f:
        for t in tensors:
            f.write('{"%s", %d, %d, %d, %d, "%s"},\n' % (t['name'],t['shape'][0]//32,t['shape'][1],t['source_offset'],t['offset'],t['sha256']))
    print('hook_sha256', hashlib.sha256(hook.encode()).hexdigest())

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('dest', type=Path);main(p.parse_args().dest)
