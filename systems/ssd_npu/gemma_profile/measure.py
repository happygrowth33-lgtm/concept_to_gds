"""On-board operator timing for the frozen Q8_0 full-model workload."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
here = Path(__file__).resolve().parent
cpu = here.parent / "cpu"
model = here.parent / "model.gguf"
clock = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
if "KV260" not in Path("/sys/firmware/devicetree/base/model").read_text() or digest(model) != "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881":
    raise RuntimeError("unexpected board or checkpoint")
if clock.with_name("scaling_governor").read_text().strip()!="userspace":
    raise RuntimeError("unexpected clock governor")
oracle = json.loads((here/"ollama.json").read_text())["prompts"]
binary = {name:{p.name:digest(p) for p in [d/"client", *sorted(d.glob("*.so"))]} for name,d in [("control",cpu),("profile",here/"runtime")]}
print(json.dumps({"binary_sha256":binary}),flush=True)
for rnd in (1,2,3):
    for i,(name,v) in enumerate(oracle.items()):
        for arm in (("control","profile") if (rnd+i)%2 else ("profile","control")):
            if clock.read_text().strip() != "1333333": raise RuntimeError("clock mismatch")
            rt = cpu if arm=="control" else here/"runtime"
            env = dict(os.environ,LD_LIBRARY_PATH=str(rt))
            env.pop("GEMMA_PROFILE_PHASE",None)
            p = subprocess.run([str(rt/"client"),str(model),"4",v["request"]["prompt"],"16"],
                               capture_output=True,text=True,env=env,timeout=90)
            if p.returncode: raise RuntimeError(p.stderr[-1000:])
            row = dict(json.loads(p.stdout), round=rnd,prompt=name,arm=arm,
                       time=datetime.datetime.now(datetime.timezone.utc).isoformat())
            r=v["response"]
            if (row["eog"] or len(row["output_ids"])!=16 or row["prompt_ids"][0]!=2 or
                r["context"]!=row["prompt_ids"][1:]+row["output_ids"] or r["response"].encode().hex()!=row["delivered_hex"]):
                raise RuntimeError("output oracle mismatch")
            row["counters"]={}
            for line in p.stderr.splitlines():
                if not line.startswith("GEMMA_PROFILE "): continue
                _,phase,group,*nums=line.split()
                metrics=dict(zip(("ns","calls","weight_bytes","k","n","graphs"),map(int,nums)))
                row["counters"].setdefault(phase,{})[group]=metrics
            if arm=="profile":
                for phase,steps in (("prefill",1),("decode",15)):
                    counter=row["counters"][phase]
                    if set(counter)!={"q","k","v","o","gate","up","down","head","extra_matmul","other"}:
                        raise RuntimeError("incomplete operator coverage")
                    if (counter["head"]["calls"]!=steps or counter["head"]["graphs"]!=steps or
                        any(counter[k]["calls"]!=18*steps for k in ("q","k","v","o","gate","up","down"))):
                        raise RuntimeError("operator trace disagrees with expected Gemma layer counts: "+json.dumps(counter))
            elif row["counters"]: raise RuntimeError("unexpected instrumented control")
            print(json.dumps(row,separators=(",",":")),flush=True)
