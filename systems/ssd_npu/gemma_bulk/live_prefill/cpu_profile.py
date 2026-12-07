from pathlib import Path
import datetime, hashlib, json, os, re, statistics, subprocess, sys
base=Path('/home/ubuntu/gemma-kv260')
bulk=base/'bulk-v1'
profile=base/'live-ffn-v1/profiler'
out=Path(sys.argv[1]);out.mkdir()
cpu=base/'evolution-v1/a53'
oracle=json.loads((bulk/'ollama.json').read_text())['prompts']
oracle['holdout']=json.loads((bulk/'holdout.json').read_text())
def run(arm,name,rnd,enable=False):
    rt=profile if arm.startswith('profile') else cpu
    env=dict(os.environ,LD_LIBRARY_PATH=str(rt),GEMMA_SAMPLER='neon',GEMMA_BATCH_THREADS='4',GEMMA_FLASH='auto',GEMMA_UBATCH='128')
    for key in ('KHH_ENABLE','LD_PRELOAD','GEMMA_FFN_PROFILE'): env.pop(key,None)
    if enable: env['GEMMA_FFN_PROFILE']='1'
    p=subprocess.run([str(rt/'client'),str(base/'model.gguf'),'4',oracle[name]['request']['prompt'],'16'],env=env,capture_output=True,text=True,check=True,timeout=100)
    x=json.loads(p.stdout); ref=oracle[name]['response']
    assert len(x['output_ids'])==16 and x['prompt_ids'][0]==2 and (x['prompt_ids'][1:]+x['output_ids'])==ref['context'] and x['delivered_hex']==ref['response'].encode().hex() and 0<x['prefill_s']<=x['ttft_s']<x['elapsed_s'] and not x['eog']
    log=out/f'{rnd}-{arm}-{name}.stderr'
    log.write_text(p.stderr)
    return dict(x,arm=arm,prompt=name,round=rnd,oracle_pass=True,time=datetime.datetime.now(datetime.timezone.utc).isoformat(),profile_events=sum(y.startswith('GEMMA_FFN ') for y in p.stderr.splitlines()))
with (out/'runs.jsonl').open('w') as f:
    for rnd in (1,2,3):
        for name in (['short','storage'] if rnd!=2 else ['storage','short']):
            row=run('cpu',name,rnd)
            f.write(json.dumps(row)+'\n');f.flush()
    row=run('cpu','holdout',0);f.write(json.dumps(row)+'\n');f.flush()
    for name in ['short','storage','holdout']:
        for arm in ('profile-off','profile-on'):
            row=run(arm,name,0,arm=='profile-on')
            if arm=='profile-on' and not row['profile_events']: raise RuntimeError('instrumentation inactive')
            f.write(json.dumps(row)+'\n');f.flush()
print(out,flush=True)
