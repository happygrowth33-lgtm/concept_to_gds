"""Build one resident head directly from the verified scalar img03 physical source stage."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
for name in ("stage", "campaign", "output"):
    parser.add_argument(name, type=lambda s: Path(s).resolve())
parser.add_argument("variant", choices=("img03", "legal2", "d4c", "d4d", "both"))
a = parser.parse_args()
if not __debug__:
    raise RuntimeError("build validation requires Python assertions")
a.output.mkdir(mode=0o700)
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def manifest(p):
    return {name: digest for digest, name in (line.split(None, 1) for line in p.read_text().splitlines())}

assert sha(a.stage/"SHA256SUMS") == "2fe058cf996587e5dedb6f059fa1a9baf79c22433a06452720376e83d0150dac"
stage_hashes = manifest(a.stage/"SHA256SUMS")
for name, digest in stage_hashes.items():
    assert sha(a.stage/name) == digest, name
pins = {
    "gemma_ffn_bridge_p2.sv": "042e2519c52a072fe7eef2cc2a9498c3e8fcd6b73c728e118e995aba5b9ff7a5",
    "pfl_fused_input_fast.v": "18b0e4dcac9ad5672df07b0c3872bd285baa15f7a76978c29c8810e6b762c0f5",
    "gemma_resident_head_legal2.sv": "68c817c2c876618abe6b2ce5644214db9e41ba8d604165325d62b1a578f5c4f6",
}
archive = manifest(a.campaign/"SHA256SUMS")
for name, digest in pins.items():
    assert archive["head200-ready/"+name] == sha(a.campaign/"head200-ready"/name) == digest, name
sources = []
used = {}
for index in [7, *range(12,23),45,46,47,49,51,52,53,54,55,57]:
    path, = (a.stage/"rtl").glob(f"{index:03d}_*")
    module = path.name[4:].split(".")[0]
    replacement = None
    if index == 54 and a.variant != "img03":
        replacement = "gemma_resident_head_legal2.sv"
    if index == 47 and a.variant in ("d4c","both"):
        replacement = "gemma_ffn_bridge_p2.sv"
    if index == 45 and a.variant in ("d4d","both"):
        replacement = "pfl_fused_input_fast.v"
    if replacement:
        assert sha(a.campaign/"dual-clock-head200/src"/path.name[4:]) == sha(path), module
        code = (a.campaign/"head200-ready"/replacement).read_text()
        path = a.output/path.name[4:]
        path.write_text(code.replace(Path(replacement).stem,module)
                            .replace("gemma_ffn_fp32_bridge_p2","gemma_ffn_fp32_bridge"))
    sources.append(str(path))
    used[path.name] = sha(path)
for name in ("gelu_groups.hex", "gelu_shapes.hex"):
    src = a.stage/"memory"/name
    assert sha(src) == sha(a.campaign/"head200-ready"/name)
    shutil.copy(src, a.output/name)
tb = Path(__file__).resolve().parents[1]/"ffn.cpp"
cmd = ["verilator", "--cc", "--exe", "--build", "-j", "2", "-O3", "-CFLAGS", "-O3 -std=c++17",
       "-Wno-fatal", "--Mdir", str(a.output/"obj"), "--top-module", "gemma_resident_head",
       "-GBODY_PORTS=4", "-I"+str(a.stage/"include"), *sources, str(tb)]
(a.output/"build.json").write_text(json.dumps({"variant":a.variant, "compiled_sha256":used, "bench_sha256":sha(tb), "cmd":cmd},indent=2)+"\n")
with (a.output/"compile.log").open("w") as log:
    subprocess.run(cmd,cwd=a.output,stdout=log,stderr=subprocess.STDOUT,check=True)
