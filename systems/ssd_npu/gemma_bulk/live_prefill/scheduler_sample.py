"""Physical CPU-only scheduling diagnostic. Short frozen prompt, measurements outside PL trials."""
from pathlib import Path
import json
import hashlib
import os
import subprocess
import sys
import time

base = Path.home() / 'gemma-kv260'
live = base / 'live-ffn-v1'
bulk = base / 'bulk-v1'
rt = bulk / 'khh1'
rd = json.loads((bulk / 'ollama.json').read_text())['prompts']['short']
out = Path(sys.argv[1])
out.mkdir()
def read(path):
    try:
        return Path(path).read_text().strip()
    except (FileNotFoundError, PermissionError, ProcessLookupError):
        return None
def scope(pid):
    cg = read(f'/proc/{pid}/cgroup')
    root = Path('/sys/fs/cgroup')
    result = {}
    for line in cg.splitlines():
        _, controllers, member = line.split(':', 2)
        if controllers and 'cpu' not in controllers.split(','): continue
        if controllers:
            root = Path('/sys/fs/cgroup/cpu')
        nodes = [root/member.strip('/')]
        while nodes[-1] != root:
            nodes.append(nodes[-1].parent)
        for node in nodes:
            result[str(node)] = {s:val for s in ('cpu.max','cpu.stat','cpu.cfs_quota_us','cpu.cfs_period_us','cpu.pressure','cpuset.cpus.effective','cpu.weight') if (val:=read(node/s)) is not None}
    return {'membership':cg,'hierarchy':result}
def services():
    return subprocess.run(['ps','-eo','comm,stat,ni,pcpu','--sort=-pcpu'],text=True,capture_output=True).stdout.splitlines()[:8]
def tasks(pid):
    records=[]
    for f in Path(f'/proc/{pid}/task').glob('*/stat'):
        s=read(f)
        if not s:continue
        x=s.rsplit(') ',1)[1].split()
        sched=(read(f.parent/'schedstat') or '0 0 0').split()
        records.append([int(f.parent.name),int(x[11])+int(x[12]),int(x[36]),*[int(v) for v in sched]])
    return records
def run(team, default):
    name=f'{"default" if default else "pinned"}-{team}'
    env={k:v for k,v in os.environ.items() if not k.startswith(('KHH_','PFL_','GEMMA_','LD_PRELOAD','KV260_DOT'))}
    env.update(LD_LIBRARY_PATH=str(rt),GEMMA_BATCH_THREADS=str(team),GEMMA_SAMPLER='neon',GEMMA_FLASH='auto',GEMMA_UBATCH='128')
    exe=rt/'client' if default else live/'profiler/affinity_client'
    if not default:env.update(GEMMA_POOL='pinned',GEMMA_POLL='0')
    pressure_before=read('/proc/pressure/cpu')
    begin=time.monotonic()
    observations=[]
    maps=set()
    complete=True
    with (out/(name+'.stderr')).open('x') as stderr,(out/(name+'.stdout')).open('x') as stdout:
        proc=subprocess.Popen([str(exe),str(base/'model.gguf'),str(team),rd['request']['prompt'],'16'],
                              stdout=stdout,stderr=stderr,env=env)
        cgroup=scope(proc.pid)
        while proc.poll() is None:
            observations.append([round(time.monotonic()-begin,3),tasks(proc.pid)])
            if not maps:
                paths=[l.split()[-1] for l in (read(f"/proc/{proc.pid}/maps") or "").splitlines() if str(rt) in l]
                if any("libllama.so" in p for p in paths): maps.update(paths)
            if time.monotonic()-begin>45:
                proc.kill();proc.wait();complete=False;break
            time.sleep(0.25)
    rec={'pool':name,'batch_threads':team,'decode_threads':team,'completed':complete,'rc':proc.returncode,
         'process_s':time.monotonic()-begin,'services':services(),'scope':cgroup,'observer_scope_after':scope(os.getpid()),
         'mapped_runtime_files':sorted(maps),'cpu_pressure_before':pressure_before,'cpu_pressure_after':read('/proc/pressure/cpu'),
         'sample_fields':['tid','system_plus_user_ticks','last_cpu','cpu_ns','runqueue_ns','timeslices'],
         'task_samples':observations,'clock_ticks_per_s':os.sysconf('SC_CLK_TCK')}
    if complete:
        assert proc.returncode==0, (name,proc.returncode)
        data=json.loads((out/(name+'.stdout')).read_text())
        assert data['prompt_ids'][1:]+data['output_ids']==rd['response']['context'] and data['delivered_hex']==rd['response']['response'].encode().hex()
        rec.update(output=data,exact=True)
    return rec

with (out/'runs.jsonl').open('x') as f:
    (out/'inventory.json').write_text(json.dumps({'scope':scope(os.getpid()),'services':services(),'pressure':read('/proc/pressure/cpu'),
         'CPUFreq':[read(f'/sys/devices/system/cpu/cpu{n}/cpufreq/scaling_cur_freq') for n in range(4)],
         'process_affinity':sorted(os.sched_getaffinity(0))},indent=2)+'\n')
    (out/'runtime.json').write_text(json.dumps({f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in [rt/'client', *rt.glob('*.so'),live/'profiler/affinity_client']},indent=2)+'\n')
    for team, default in [(4,True),(1,False),(3,False),(2,False),(4,False)]:
        row=run(team,default);f.write(json.dumps(row)+'\n');f.flush()
        print(row['pool'],row['rc'],row.get('output',{}).get('elapsed_s'),flush=True)
