"""Check the small recorded results without a GGUF, RTL tools or NumPy."""
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
verify=HERE/"verify"
for line in (HERE/"rtl.sha256").read_text().splitlines():
    digest,name=line.split()
    assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==digest
all_rows=json.loads((verify/"compare.json").read_text())
assert len(all_rows)==24
expected_totals={"ffn":(4096,"33b40bcead638eac9b966866c96343d54ec4a59b5f4abe280881ac6fc6c2ea02"),"qkv":(1536,None)}
cases=0
total=0
for group,(nrows,known_hash) in expected_totals.items():
    for n in (1,2,4):
        for stall in (False,True):
            pair=[r for r in all_rows if r["group"]==group and r["engines"]==n and r["seeded_stall"]==stall]
            assert len(pair)==2
            a,b=sorted(pair,key=lambda r:r["implementation"])
            assert a["implementation"]=="baseline" and b["implementation"]=="candidate"
            for field in ("values_sha256","rows_indices_cycles_sha256","cycles","ports","rows","input_bytes","result_bytes","peak_concurrent"):
                assert a[field]==b[field],field
            assert nrows==b["rows"] and b["input_bytes"]==n*688+nrows*680 and b["result_bytes"]==nrows*8
            assert b["all_row_cycles_and_ids_equal"] and b["cycle_delta"]==b["byte_delta"]==0
            if known_hash: assert b["values_sha256"]==known_hash
            total+=nrows
            cases+=1
edges=json.loads((verify/"edge-results.json").read_text())
assert all(x["pass"] for x in edges)
assert 8==sum(x["reset_after_accepted_beats"]>=0 for x in edges)
assert {0,1,2,3}=={x["flags"] for x in edges}
assert total==33792 and cases==12 and sum(x["complete_commands"] for x in edges)==38
assert "Induction step proven: SUCCESS!" in (verify/"formal/control.log").read_text()
assert "SAT proof finished - no model found: SUCCESS!" in (verify/"formal/sector.log").read_text()
base,fix=json.loads((verify/"mapped.json").read_text())
assert [(r["LUT1_to_6"],r["FF"],r["DSP48E2"]) for r in (base,fix)]==[(11499,9641,140),(9606,9201,140)]
print("PASS 12 matched runs; 33792 candidate oracle row checks; cycle, bytes and per-row output hashes all matched; 38 directed commands; 8 resets; sector proof and control induction passed; 4-engine mapping verified.")
