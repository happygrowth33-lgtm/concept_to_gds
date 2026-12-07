from pathlib import Path
import os,subprocess,time,json,sys
base=Path.home()/'gemma-kv260';p=base/'live-ffn-v1/profiler';rt=base/'bulk-v1/khh1';ref=json.loads((base/'bulk-v1/ollama.json').read_text())['prompts']['short']
for mode,poll in [('pinned','0'),('pinned','50'),('unpinned','50')]:
 env=dict(os.environ,LD_LIBRARY_PATH=str(rt),GEMMA_POOL=mode,GEMMA_POLL=poll,GEMMA_BATCH_THREADS='4',GEMMA_SAMPLER='neon',GEMMA_UBATCH='128',GEMMA_FLASH='auto')
 start=time.monotonic()
 with open(mode+poll+'.stderr','w') as err:
  try:q=subprocess.run([str(p/'affinity_client'),str(base/'model.gguf'),'4',ref['request']['prompt'],'16'],env=env,stderr=err,stdout=subprocess.PIPE,timeout=65)
  except subprocess.TimeoutExpired: print(json.dumps(dict(mode=mode,poll=poll,timeout=65)),flush=True);continue
 x=json.loads(q.stdout);assert ref['response']['context']==x['prompt_ids'][1:]+x['output_ids'] and ref['response']['response'].encode().hex()==x['delivered_hex']
 print(json.dumps(dict(x,process_s=time.monotonic()-start,mode=mode,poll=poll)),flush=True)
