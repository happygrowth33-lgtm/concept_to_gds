"""Recompute copy timings from the reserved DMA-heap allocation probe."""
import json
from pathlib import Path
import re
import statistics
import sys

source=Path(sys.argv[1]).read_text().splitlines()
sizes=[int(a) for s in source if (m:=re.fullmatch(r'allocate role=\S+ bytes=(\d+) allocation_init_ns=\d+ success=1',s)) for a in m.groups()]
assert len(sizes)==13 and sum(sizes)==367415296 and 'all_bytes_verified=1' in source
report={'reserved_concurrent_bytes':sum(sizes),'regions':len(sizes),'all_data_verified':True}
for dest in ['ordinary','cma_dmabuf']:
    rows=[tuple(map(int,m.groups())) for s in source if (m:=re.fullmatch(rf'copy traversal=(\d+) dest={dest} bytes=(\d+) copy_ns=(\d+) with_sync_ns=(\d+)',s))]
    assert [r[0] for r in rows]==list(range(1,17)) and all(r[1]==106536960 and 0<r[2]<=r[3] for r in rows)
    res={}
    for label,scope in [('first',rows[:1]),('after_first_15',rows[1:]),('all16',rows)]:
        total=sum(r[1] for r in scope)
        cp=sum(r[2] for r in scope)
        sync=sum(r[3] for r in scope)
        res[label]={'bytes':total,'copy_s':cp/1e9,'sync_inclusive_s':sync/1e9,'median_copy_ms':statistics.median(r[2] for r in scope)/1e6,'copy_GBps':total/cp,'with_sync_GBps':total/sync}
    report[dest]=res
print(json.dumps(report,indent=2))
