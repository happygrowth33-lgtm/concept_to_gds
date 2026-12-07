"""Summarize sampled Linux per-worker execution and runnable waiting times."""
import json
import sys
from pathlib import Path

out=Path(sys.argv[1])
rows=[]
for line in (out/'runs.jsonl').read_text().splitlines():
    x=json.loads(line)
    first={}
    latest={}
    for stamp,tasks in x['task_samples']:
        for tid,ticks,cpu,time_ns,wait_ns,slices in tasks:
            first.setdefault(tid,(time_ns,wait_ns))
            latest[tid]=(time_ns,wait_ns)
    cpu=sum(latest[k][0]-v[0] for k,v in first.items())/1e9
    wait=sum(latest[k][1]-v[1] for k,v in first.items())/1e9
    data=x.get('output',{})
    rows.append(dict(pool=x['pool'],completed=x['completed'],process_s=x['process_s'],
             token_rate=16/data['elapsed_s'] if data else None,app_s=data.get('elapsed_s'),prefill_s=data.get('prefill_s'),
             cumulative_sampled_cpu_s=cpu,cumulative_sampled_runnable_wait_s=wait,
             estimated_process_CPU_cores=cpu/x['process_s'],scope=x['scope']['membership'],
             quotas={k:y.get('cpu.max',y.get('cpu.cfs_quota_us')) for k,y in x['scope']['hierarchy'].items()}))
print(json.dumps(rows,indent=2))
