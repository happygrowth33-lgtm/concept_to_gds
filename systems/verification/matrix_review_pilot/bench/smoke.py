"""Smoke-check the three published implementations and compile error isolation."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
root = here.parents[3]
# Exercise each level on each factor. This schedule is for clean smoke only.
schedule = [[i%3,(i//3+i)%3,(i//2)%3,(i//2+i)%3] for i in range(8)]
cases = {
    "storage_original": ("storage_filter","designs/storage_filter/rtl/storage_filter.v"),
    "storage_pipelined": ("storage_filter","designs/storage_filter/variants/pipelined/storage_filter.v"),
    "gemm_original": ("gemm_tile","designs/gemm_tile/rtl/gemm_tile.v"),
}
results = {}
for name,(design,path) in cases.items():
    for seed in (17,29,43):
        cmd = [sys.executable,str(here/"runner.py"),"--design",design,"--rtl",str(root/path),
               "--policy",json.dumps({"schedule":schedule}),"--seed",str(seed)]
        result = json.loads(subprocess.check_output(cmd,text=True))
        results[f"{name}-{seed}"] = result
        assert result["status"]=="pass" and result["checked_cycles"]==640,(name,seed,result)
# A second process must reproduce the same logical trace, with runtime free to vary.
again = json.loads(subprocess.check_output(cmd,text=True))
assert again["trace_sha256"] == result["trace_sha256"]
with tempfile.TemporaryDirectory() as td:
    broken = Path(td)/"invalid.v"
    broken.write_text("module broken( @ endmodule\n")
    bad_cmd = cmd.copy()
    bad_cmd[bad_cmd.index("--rtl")+1] = str(broken)
    bad = subprocess.run(bad_cmd,text=True,capture_output=True)
    diagnostic = json.loads(bad.stdout)
    assert bad.returncode != 0 and diagnostic["status"] == "error"
(here/"smoke-results.json").write_text(json.dumps(results,indent=2)+"\n")
print(f"{len(results)} clean runs, {sum(r['checked_cycles'] for r in results.values())} edges")
