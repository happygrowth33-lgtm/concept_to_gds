"""Summarize the six read-only KHH2 hardware decode records that set the simulator cap."""
import hashlib
import json
from pathlib import Path
import re
import statistics
import sys

base=Path(sys.argv[1])
rows=[]
for i in (1,2,3):
    for shape in ("short","storage"):
        name=f"{i}-head-{shape}.stderr"
        p=base/name
        lines=[s for s in p.read_text().splitlines() if s.startswith("KHH_DMA phase=decode ")]
        assert len(lines)==1
        kv=dict(re.findall(r"(\w+)=(\w+)",lines[0]))
        assert int(kv["calls"])==15 and int(kv["ports"])==4 and int(kv["flagged_calls"])==0
        c,b=int(kv["cycles"]),int(kv["bytes"])
        rows.append(dict(file=name,sha256=hashlib.sha256(p.read_bytes()).hexdigest(),cycles=c,bytes=b,
                         decimal_gbs=b/(5*c)))
rate=statistics.median(r["decimal_gbs"] for r in rows)
assert round(rate,3)==12.229
print(json.dumps(dict(head_clk_ns=5,phase="decode",median_decimal_gbs=rate,model_decimal_gbs=12.229,
                      scope="KHH2 sustained full-vocabulary four-port read service; mixed R/W assumption for simulation",samples=rows),indent=2))
