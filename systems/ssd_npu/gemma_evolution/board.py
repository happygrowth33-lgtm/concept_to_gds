"""On-board executor, called by evaluate.py with a single JSON request on stdin."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
model = root.parent / "model.gguf"
if hashlib.sha256(model.read_bytes()).hexdigest() != "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881":
    raise ValueError("model digest mismatch")
if "KV260" not in Path("/sys/firmware/devicetree/base/model").read_text():
    raise ValueError("unexpected board")
governor = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
clock = governor.with_name("scaling_cur_freq")
if governor.read_text().strip() != "userspace" or clock.read_text().strip() != "1333333":
    raise ValueError("clock contract mismatch")
req = json.load(sys.stdin)
arms = req["arms"]
allowed = {"sampler": ("native", "direct", "neon"), "ubatch": (8, 16, 32, 128),
           "flash": ("auto", "off", "on"), "batch_threads": (2, 3, 4), "cpu_tuning": ("generic", "a53")}
for name, config in arms.items():
    if set(config) != set(allowed) or any(config[k] not in v for k, v in allowed.items()):
        raise ValueError("invalid genome")
binary_hashes = {d.name: {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.iterdir()
                           if p.is_file()} for d in [root/"generic", root/"a53"]}
if binary_hashes != json.loads((root / "binary-manifest.json").read_text()):
    raise ValueError("runtime binary digest mismatch")

def execute(arm, rnd, name):
    cfg = arms[arm]
    runtime = root / cfg["cpu_tuning"]
    env = {k:v for k,v in os.environ.items() if not k.startswith(("GEMMA_", "KV260_DOT_"))}
    env.update({"LD_LIBRARY_PATH": str(runtime),
                "GEMMA_SAMPLER": cfg["sampler"], "GEMMA_UBATCH": str(cfg["ubatch"]),
                "GEMMA_FLASH": cfg["flash"], "GEMMA_BATCH_THREADS": str(cfg["batch_threads"])})
    start = dt.datetime.now(dt.timezone.utc).isoformat()
    proc = subprocess.run([str(runtime/"client"), str(model), "4", req["prompts"][name], "16"],
                          env=env, capture_output=True, text=True, timeout=90)
    result = dict(arm=arm, round=rnd, prompt=name, measured_at=start, exit_code=proc.returncode)
    if proc.returncode:
        result["error"] = proc.stderr[-1000:]
    else:
        result.update(json.loads(proc.stdout))
        result["runtime_flash"] = [s for s in proc.stderr.splitlines()
                                    if "flash_attn" in s or "Flash Attention" in s]
    if clock.read_text().strip() != "1333333":
        raise RuntimeError("clock changed between observations")
    return result

rows = []
for rnd in range(1, 4):
    for i, name in enumerate(["short", "storage"]):
        order = ("parent", "candidate") if (rnd+i+req["generation"])%2 == 0 else ("candidate", "parent")
        for arm in order:
            rows.append(execute(arm, rnd, name))
for arm in ("parent", "candidate"):
    rows.append(execute(arm, 0, "holdout"))
print(json.dumps(dict(rows=rows, binary_hashes=binary_hashes, finished_at=dt.datetime.now(dt.timezone.utc).isoformat())))
