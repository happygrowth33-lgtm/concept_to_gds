import datetime,json,os,subprocess,sys,time
from pathlib import Path
out=Path(sys.argv[1]);out.mkdir()
kind=sys.argv[2]
pinned=(len(sys.argv)>3 and sys.argv[3]=='pinned')
base=Path.home()/'gemma-kv260'; bulk=base/'bulk-v1';prof=base/'live-ffn-v1/profiler'
oracle=json.loads((bulk/'ollama.json').read_text())['prompts']
for name in ['short','storage']:
    for enabled in [True,False]:
        rd=oracle[name];label=name+('-on' if enabled else '-off')
        env=dict(os.environ,LD_LIBRARY_PATH=str(prof),GEMMA_SAMPLER='neon',GEMMA_BATCH_THREADS='4',GEMMA_FLASH='auto',GEMMA_UBATCH='128',GEMMA_FFN_PROFILE=str(int(enabled)))
        if pinned:env.update(GEMMA_POOL='pinned',GEMMA_POLL='0')
        if kind=='head':env.update(KHH_ENABLE='1',KHH_VERIFY='0',LD_PRELOAD=str(bulk/'libkhh_user.so'))
        started=time.monotonic()
        with (out/(label+'.stderr')).open('w') as err, (out/(label+'.json')).open('w') as stdout:
            proc=subprocess.run([str(prof/('affinity_client' if pinned else 'prefill')),str(base/'model.gguf'),'4',rd['request']['prompt'],'1'],env=env,stdout=stdout,stderr=err,timeout=120)
        if proc.returncode:raise RuntimeError((name,proc.returncode))
        x=json.loads((out/(label+'.json')).read_text()); n=len(x['prompt_ids'])
        assert len(x['output_ids'])==1 and not x['eog'] and x['prompt_ids'][1:]+x['output_ids']==rd['response']['context'][:n] and rd['response']['response'].encode().startswith(bytes.fromhex(x['delivered_hex']))
        print('DONE',label,'kind',kind,'wall',time.monotonic()-started,'app',x['elapsed_s'],flush=True)
