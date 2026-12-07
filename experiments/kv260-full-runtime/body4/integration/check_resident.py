"""Replay a real GGUF through the same GGML graph/DSOs for both residency modes."""
import argparse
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

p=argparse.ArgumentParser()
for n in ['base','graph','provider','model','output']:
    p.add_argument('--'+n,type=lambda x:Path(x).resolve(),required=True)
a=p.parse_args()
a.output.mkdir(exist_ok=True,parents=True)
prompts=json.loads((a.base/'prompts.json').read_text())
oracle=json.loads((a.base/'reference.json').read_text())
def selected(lines,tag):
    return [dict(w.split('=',1) for w in line.split()[1:]) for line in lines if line.startswith(tag+' ')]
def check(ok,why):
    if not ok:
        raise ValueError(why)
rows=[]
for name in ('short','storage'):
    for mode in ('per_call','resident'):
        env=dict(os.environ,DYLD_LIBRARY_PATH=str(a.graph),DYLD_INSERT_LIBRARIES=f'{a.graph}/router.dylib:{a.graph}/head.dylib',
          FC_SCALAR_DSO=str(a.graph/'leaf.dylib'),FC_FOUR_DSO=str(a.provider),FC_PROJECTION='prg',KHH_ENABLE='1',KHH_VERIFY='0',
          FC_VERIFY='1',PFL_ENABLE='0',GEMMA_SAMPLER='neon',GEMMA_FLASH='auto',GEMMA_UBATCH='128',GEMMA_BATCH_THREADS='3',
          GGML_NO_BACKTRACE='1',FC_PRJ4_WEIGHTS=mode,FC_PRJ4_MODEL=str(a.model),FC_PRJ4_SPIN_US='0')
        log=a.output/f'{name}-{mode}.log'
        t=time.monotonic_ns()
        with log.open('x') as stderr:
            cmd=[a.base/'host-mac/client',a.model,'3',prompts[name],'16']
            r=subprocess.run(cmd,env=env,stderr=stderr,stdout=subprocess.PIPE,timeout=360,check=True)
        wall=time.monotonic_ns()-t
        result=json.loads(r.stdout)
        check(all(result[k]==oracle[name][k] for k in ('prompt_ids','output_ids','delivered_hex','eog')),'golden output')
        raw=log.read_text().splitlines()
        stage,=selected(raw,'FC_PRJ4_STAGE')
        jobs=selected(raw,'FC_BODY4')
        four=sum(x['route']=='four_b1' for x in selected(raw,'FC_ROUTE'))
        fifth=sum(x['route']=='fifth_b8' for x in selected(raw,'FC_ROUTE'))
        samples=selected(raw,'FC_CHECK')
        heads=selected(raw,'KHH_HOOK')
        w=sum(int(x['host_weight_bytes']) for x in jobs)
        check(len(jobs)==four and four>0 and fifth>0 and stage['mode']==mode and int(stage['cold_ns'])>0,'dispatch')
        check(len(samples)==126*17 and all(int(x['errors'])==0 for x in samples),'oracle samples')
        check(sum(int(x['calls']) for x in heads)==17 and all(int(x['errors'])==int(x['fallback'])==0 for x in heads),'head')
        check((w==0 and int(stage['host_weight_bytes'])==106536960 and int(jobs[-1]['resident_runs'])==four)
              if mode=='resident' else w>0 and int(stage['host_weight_bytes'])==0,'residency accounting')
        rows.append({'workload':name,'mode':mode,'output_ids':result['output_ids'],'delivered_bytes_match':True,'four_b1':four,'fifth_b8':fifth,
          'Q40_checks':sum(int(x['samples']) for x in samples),'cold_weight_bytes':int(stage['host_weight_bytes']),
          'subsequent_host_weight_bytes':w,'same_process_total_ns':wall,'host_cold_ns':int(stage['cold_ns']),
          'accelerator_mock':True,'physical_token_s':None,'log_sha256':hashlib.sha256(log.read_bytes()).hexdigest()})
        print(name,mode,four,fifth,w,flush=True)
(a.output/'results.json').write_text(json.dumps({'runtime':'same Mac client, same GGML graph and same ioctl/backend doubles; CLI captures use warmed prompt scoring and cold process time separately','runs':rows},indent=2)+'\n')
