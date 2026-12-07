from pathlib import Path
import datetime,json,os,subprocess,sys,time
out=Path(sys.argv[1]);out.mkdir()
team=int(sys.argv[2]) if len(sys.argv)>2 else 4
assert team in (3,4)
base=Path.home()/'gemma-kv260';bulk=base/'bulk-v1'
oracle=json.loads((bulk/'ollama.json').read_text())['prompts']
oracle['holdout']=json.loads((bulk/'holdout.json').read_text())
def invoke(arm,name,rnd,shadow,pinned=True):
    rt=bulk/'khh2'  # Equal shared objects in both arms. KHH_ENABLE selects hardware.
    env={k:v for k,v in os.environ.items() if not k.startswith(('LD_PRELOAD','GEMMA_','KHH_','PFL_','KV260_DOT'))}
    env.update(LD_LIBRARY_PATH=str(rt),GEMMA_SAMPLER='neon',GEMMA_BATCH_THREADS=str(team),GEMMA_FLASH='auto',GEMMA_UBATCH='128')
    if arm=='head':env.update(KHH_ENABLE='1',KHH_VERIFY=str(int(shadow)),LD_PRELOAD=str(bulk/'libkhh2_user.so'))
    ref=oracle[name]['response'];namebase=f'{rnd}-{arm}-{name}'
    exe=base/'live-ffn-v1/profiler/affinity_client' if pinned else rt/'client'
    if pinned:env.update(GEMMA_POOL='pinned',GEMMA_POLL='0')
    start=time.monotonic();begin=datetime.datetime.now(datetime.timezone.utc).isoformat()
    print('Starting',begin,namebase,flush=True)
    with (out/(namebase+'.stderr')).open('w') as err, (out/(namebase+'.json')).open('w') as result:
        rc=subprocess.run([str(exe),str(base/'model.gguf'),str(team),oracle[name]['request']['prompt'],'16'],env=env,stdout=result,stderr=err,timeout=100 if pinned else 30).returncode
    if rc:raise RuntimeError((namebase,rc))
    x=json.loads((out/(namebase+'.json')).read_text())
    assert x['threads']==team and x['prompt_ids'][0]==2 and len(x['output_ids'])==16 and not x['eog']
    assert x['prompt_ids'][1:]+x['output_ids']==ref['context'] and x['delivered_hex']==ref['response'].encode().hex()
    assert 0<x['prefill_s']<=x['ttft_s']<x['elapsed_s']
    records={}
    raw=(out/(namebase+'.stderr')).read_text()
    masks=[line.split('cpus=')[-1] for line in raw.splitlines() if line.startswith('GEMMA_POOL_WORKER ')]
    assert sorted(masks)==['0','1','2']
    if arm=='head':
        for k in ('KHH_DMA','KHH_HOOK','KHH_DECISION','KHH_STAGE'):
            rec=[dict(i.split('=',1) for i in line.split()[1:]) for line in (out/(namebase+'.stderr')).read_text().splitlines() if line.startswith(k+' ')]
            records[k]=rec
        stage=records['KHH_STAGE']
        assert len(stage)==1 and int(stage[0]['ports'])==4
        assert [stage[0]['weight_xor'+str(p)] for p in range(4)]==['24a91349','588fd2c3','edbff11b','eca2dde6']
        for phase,n in [('warmup',1),('prefill',1),('decode',15)]:
            a=[r for r in records['KHH_DMA'] if r['phase']==phase];h=[r for r in records['KHH_HOOK'] if r['phase']==phase]
            assert len(a)==len(h)==1 and int(a[0]['bytes'])==n*178260672 and int(a[0]['rows'])==n*262144 and int(a[0]['cycles'])>0
            for port in range(4):
                d=a[0];idx=str(port)
                assert int(d['ports'])==4 and int(d['bytes'+idx])==n*44565168
                assert int(d['beats'+idx])==n*2785323 and int(d['rows'+idx])==n*65536
                assert int(d['flags_or'+idx])==int(d['flagged_calls'+idx])==0
            assert int(h[0]['calls'])==int(h[0]['certified'])==n and int(h[0]['fallback'])==int(h[0]['errors'])==0
            assert int(h[0]['checked'])==(n if shadow else 0)
        assert [int(r['token']) for r in records['KHH_DECISION'] if r['phase']!='warmup']==x['output_ids']
    return dict(x,prompt=name,arm=arm,round=rnd,shadow=shadow,pinned=pinned,batch_threads=team,begin=begin,wall_s=time.monotonic()-start,exact=True,device=records)
with (out/'runs.jsonl').open('x') as f:
    # Preserve a separately identified original 4/4 attempt first. If it times
    # out, the paired campaign remains runnable under an isolated scheduler change.
    if team==4:
      try:
        original=invoke('head','short',-2,False,pinned=False)
        (out/'original-default.json').write_text(json.dumps(original)+'\n')
      except subprocess.TimeoutExpired:
        (out/'original-default.json').write_text(json.dumps(dict(pinned=False,timeout=30))+'\n')
    for rnd in [1,2,3]:
        for i,n in enumerate(('short','storage')):
            for arm in (('head','cpu') if (rnd+i)%2 else ('cpu','head')):
                f.write(json.dumps(invoke(arm,n,rnd,False))+'\n');f.flush()
    for arm in ('head','cpu'):
        f.write(json.dumps(invoke(arm,'holdout',0,False))+'\n');f.flush()
    f.write(json.dumps(invoke('head','short',-1,True))+'\n')
