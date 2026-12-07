"""Compute effective physical weights/activation throughput from per-request device receipts."""
from pathlib import Path
from statistics import median
import argparse
import json
p=argparse.ArgumentParser()
p.add_argument('evidence',type=Path)
p.add_argument('--ratio',type=float,default=2)
a=p.parse_args()
f=json.loads((a.evidence/'quiescence-end.json').read_text())['pl0_ref_hz']*a.ratio
runs=[json.loads(x) for x in (a.evidence/'model/runs.jsonl').read_text().splitlines()]
k=[x for x in runs if x['arm']=='head' and x['round'] in (1,2,3)]
assert len(k)==6 and all(x['exact'] for x in runs)
reports=[]
for x in k:
 for raw in x['device']['KHH_DMA']:
    if raw['phase']=='warmup':continue
    report={key:int(raw[key]) for key in ['calls','cycles','ioctl_ns','driver_ns','bytes','rows']}
    reports.append(report)
sums={key:sum(x[key] for x in reports) for key in reports[0]}
assert sums['calls']==96
print(json.dumps(dict(requests=len(k),clock_hz_from_pl0_and_mmcm=f,**sums,
    bytes_per_head=sums['bytes']/sums['calls'],
    average_driver_ms_per_head=sums['driver_ns']/sums['calls']/1e6,
    avg_active_fabric_ms_per_head=sums['cycles']/f/sums['calls']*1000,
    active_fabric_GBps=sums['bytes']*f/sums['cycles']/1e9,
    driver_wall_GBps=sums['bytes']/sums['driver_ns'],
    syscall_wall_GBps=sums['bytes']/sums['ioctl_ns']),indent=2))
