"""Verify the compact evidence without running synthesis or distributing raw model weights."""
import hashlib
import json
from pathlib import Path

here=Path(__file__).resolve().parent
for line in (here/"rtl.sha256").read_text().splitlines():
    digest,path=line.split()
    assert hashlib.sha256((here/path).read_bytes()).hexdigest()==digest
old=json.loads((here.parent/"verify/compare.json").read_text())
new=json.loads((here/"verify/replay/compare.json").read_text())
# The complete records include hashes over each row's value, ID, commit cycle, and per-port counters.
assert old==new and len(new)==24
assert sum(r["rows"] for r in new if r["implementation"]=="candidate")==33792
for rev in (1,2):
    data=json.loads((here/f"verify/runs/boundary-rev{rev}/result.json").read_text())
    assert len(data["cases"])==4
    for c in data["cases"]:
        if rev==1: assert c["command"]==1 and c["accepted_total"]==130 and c["expected_total"]==129
        else: assert c["status"]=="pass" and c["row_results"]==160 and c["exact_beats"]==8531
stats=json.loads((here/"verify/mapped.json").read_text())
assert [(x["LUT1_to_6"], x["FF"], x["DSP48E2"]) for x in stats]==[(9606,9201,140),(9690,9201,140)]
assert "SAT proof finished - no model found: SUCCESS!" in (here/"verify/always-valid-formal.log").read_text()
assert "Induction step proven: SUCCESS!" in (here/"verify/local-formal.log").read_text()
print("PASS 4 over-offer failures reproduced in rev1, 4 exact guarded passes; all twelve bounded-source jobs unchanged, 33792 exact row results, 84 additional mapped LUTs and equal FF/DSP counts.")
