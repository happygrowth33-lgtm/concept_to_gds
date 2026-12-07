"""CPU-only preliminary A/B. Same three pinned workers, two views of ggml idle work."""
from pathlib import Path
import datetime
import json
import os
import subprocess
import sys
import time

out=Path(sys.argv[1]);out.mkdir()
base=Path.home()/'gemma-kv260'
bulk=base/'bulk-v1'
oracle=json.loads((bulk/'ollama.json').read_text())['prompts']
oracle['holdout']=json.loads((bulk/'holdout.json').read_text())
runs=[]
for rnd in [1,2,3,0]:
    for i,name in enumerate(('short','storage') if rnd else ('holdout',)):
        order=[0,50] if (i+rnd)%2 else [50,0]
        for poll in order:
            label=f'{rnd}-{name}-{poll}'
            env={k:v for k,v in os.environ.items() if not k.startswith(('GEMMA_','KHH_','PFL_','LD_PRELOAD'))}
            env.update(GEMMA_POOL='pinned',GEMMA_POLL=str(poll),GEMMA_BATCH_THREADS='3',GEMMA_UBATCH='128',GEMMA_FLASH='auto',GEMMA_SAMPLER='neon',LD_LIBRARY_PATH=str(bulk/'khh1'))
            begin=datetime.datetime.now(datetime.timezone.utc).isoformat()
            with (out/(label+'.stderr')).open('x') as f:
                r=subprocess.run([str(base/'live-ffn-v1/profiler/affinity_client'),str(base/'model.gguf'),'3',oracle[name]['request']['prompt'],'16'],env=env,stderr=f,stdout=subprocess.PIPE,timeout=60,check=True)
            x=json.loads(r.stdout)
            obs=(out/(label+'.stderr')).read_text()
            assert f'GEMMA_POOL mode=pinned members=3 poll={poll} checked=3' in obs and 'KHH_DMA' not in obs
            expected=oracle[name]['response']
            assert len(x['output_ids'])==16 and x['prompt_ids'][1:]+x['output_ids']==expected['context'] and x['delivered_hex']==expected['response'].encode().hex()
            with (out/'runs.jsonl').open('a') as f:f.write(json.dumps(dict(x,arm=f'poll{poll}',prompt=name,round=rnd,begin=begin,exact=True))+'\n')
