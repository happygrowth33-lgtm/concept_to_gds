from pathlib import Path
import json,os,subprocess,time
base=Path.home()/'gemma-kv260'
r=base/'evolution-v1/a53'
prompt='The capital of France is'
for threads in [1,3,4]:
    env=dict(os.environ,LD_LIBRARY_PATH=str(r),GEMMA_SAMPLER='neon',GEMMA_UBATCH='128',GEMMA_FLASH='auto')
    wall=time.monotonic()
    with open(f'cpu{threads}-diag.stderr','w') as err:
        p=subprocess.run([str(r/'client'),str(base/'model.gguf'),str(threads),prompt,'16'],env=env,capture_output=False,stdout=subprocess.PIPE,stderr=err,timeout=150)
    x=json.loads(p.stdout); print(json.dumps(dict(x,total_process_s=time.monotonic()-wall)),flush=True)
