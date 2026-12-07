"""Measure external CPU use on the benchmark's three CPUs between requests."""
from pathlib import Path
import time

def cpu_times():
    rows={}
    for line in Path('/proc/stat').read_text().splitlines():
        fields=line.split()
        if fields and fields[0] in ('cpu0','cpu1','cpu2','cpu3'):
            counts=[int(v) for v in fields[1:9]]
            rows[fields[0]]=(sum(counts),sum(counts[3:5]))
    return rows

def sample():
    before=cpu_times()
    start=time.monotonic()
    time.sleep(0.75)
    after=cpu_times()
    busy={}
    for k in before:
        total=after[k][0]-before[k][0]
        idle=after[k][1]-before[k][1]
        if total<=0: raise RuntimeError('CPU accounting missing '+k)
        busy[k]=(total-idle)/total
    core=sum(busy['cpu'+str(i)] for i in range(3))
    return {'ticks_before':before,'ticks_after':after,'interval_s':time.monotonic()-start, 'busy_fraction':busy, 'busy_cores_0_2':core,
            'quiet':core<=0.15 and max(busy['cpu'+str(i)] for i in range(3))<=0.15}
