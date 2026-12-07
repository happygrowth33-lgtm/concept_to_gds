#!/usr/bin/env python3
"""Physical, same-image Gemma sweep over the number of gate/up prefill pairs."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess

from noise import sample

CAMPAIGN = Path(__file__).resolve().parent
BASE = Path("/home/ubuntu/gemma-kv260")
LIVE = BASE / "live-ffn-v1"
BULK = BASE / "bulk-v1"
RT = CAMPAIGN / "runtime-gen2"
GEN1 = CAMPAIGN / "runtime-gen1"
MODEL = BASE / "model.gguf"
CLIENT = LIVE / "profiler/affinity_client"
HEAD = BULK / "libkhh_user.so"
CLOCK = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
FIRMWARE = "kv260-head-prefill-dma"
DIGESTS = {
    "model.gguf": "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881",
    "affinity_client": "0a0e6fbe4c6392491b3c685a2ee746e34ef88f0bea3e5a28a19d73dc58387772",
    "libggml-cpu.so": "878d02f553401e85b44e6b13c01b2c4428f4f172a946d1c0c41080d1b890974f",
    "libllama.so": "0c89a99e75e31be4bd275fa659b16531d85ffb43834f5b223ec7dc2ca6167e21",
    "libpfl_project.so": "df95832fde3813bab9f1c7219cddb5c12a25fdb490ad9f87c5deaa54b26a3fd3",
    "libggml-base.so": "fb052f040b8576ab2b48dc71d804416041a0d366918baf6f073ebfcbb4f6ea1f",
    "libggml.so": "0758b3beb6eb627fafd8c0c188c54d3e14b268355480f4c7b36e057e7cb27130",
    "libkhh_user.so": "04bbe9a4ca1841b6e24dba07bfcd3a6ff2760a33a18cad0f98bb99653507ad3c",
    "ollama.json": "7b613736c5a13d3abbb8983e87661b55bb9f404a45558d3c5c19fea908593957",
    "holdout.json": "9d7d80868ab35f613b1b18cc8c60abf6de61f40c37f6ca6ed209fe8ac6992ecd",
}
POSITIONS = {"short": 6, "storage": 28, "holdout": 19}
PHASES = {"warmup": 1, "prefill": 1, "decode": 15}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def events(text, tag):
    out = []
    for line in text.splitlines():
        if line.startswith(tag + " "):
            fields = dict(pair.split("=", 1) for pair in line.split()[1:])
            out.append({k: int(v) if re.fullmatch(r"-?\d+", v) else v for k, v in fields.items()})
    return out


def check_head(text, output):
    dma, hook, choices = [events(text, tag) for tag in ("KHH_DMA","KHH_HOOK","KHH_DECISION")]
    for group in dma, hook:
        require([e["phase"] for e in group] == list(PHASES), "KHH summary phases")
    for f,h in zip(dma, hook):
        count = PHASES[f["phase"]]
        require(f["calls"] == h["calls"] == h["certified"] == count and
                f["rows"] == 262144*count and f["bytes"] == 178259296*count and
                f["cycles"] > 0 and h["fallback"] == h["errors"] == 0, "head coverage/fallback")
    schedule = [p for p,c in PHASES.items() for _ in range(c)]
    require([c["phase"] for c in choices] == schedule and
            [c["token"] for c in choices[1:]] == output, "head decision coverage or token mismatch")
    return {"head_dma":dma, "head_hooks":hook, "head_token_decisions":choices}


def check_layers(text, requested, n, audit):
    launches, returns, apply, roles = [events(text,tag) for tag in
                                      ("PFL_LAUNCH","PFL_RETURN","PFL_APPLY","PFL_ROLE_TIME")]
    require("PFL_FAIL" not in text and not events(text,"PFL_NATIVE"), "PFL failed or fell back")
    layers = range(min(requested,17))
    expected = [(i,s,min(8,n-s)) for i in layers for s in range(0,n,8)]
    for rows in launches, returns:
        require([(x["layer"],x["first"],x["batch"]) for x in rows] == expected,
                "missing, reordered or duplicated per-layer tile")
    for x,r in zip(launches,returns):
        b = x["batch"]
        payload = 32768*b
        require(x["backend"] == "physical" and
                (x["rows"],x["outputs"],x["checked"],x["flags"]) ==
                (4096,4096*b,4096*b if audit else 0,0), "PFL backend, arithmetic check or geometry")
        require((x["bytes"],x["act_beats"],x["weight_beats"],x["result_bytes"],x["result_words"]) ==
                (2785280+688*b,43*b,174080,payload,0), "input/output byte accounting")
        require(r["transport"] == "dma" and r["write_bytes"] == payload and
                r["pio_words"] == r["write_fault"] == 0 and
                payload//256 <= r["b_responses"] <= payload//16, "DMA completion accounting")
        require(x["cycles"]>0 and x["device_ns"]>0 and
                0<x["kernel_ns"]<=x["ioctl_ns"]<=x["submit_ns"], "PFL time boundaries")
    require([e["layer"] for e in apply] == [i for i in layers for _ in range(2)] and
            [(e["layer"],e["role"]) for e in roles] == [(e["layer"],e["role"]) for e in apply],
            "per-layer role coverage")
    for i in layers:
        pair = apply[2*i:2*i+2]
        require({e["role"] for e in pair} == {"gate","up"} and
                [e["same_pair"] for e in pair] == [0,1] and
                all(e["positions"] == n and e["returned"] == n*2048 and e["native_skipped"] == 1
                    for e in pair), "native operation bypass or pair identity")
    return {"actual_layers":list(layers),"q40_shadow_outputs":sum(e["checked"] for e in launches),
            "pfl_launch":launches,"pfl_return":returns,"pfl_apply":apply,"pfl_roles":roles}


def check_traces(prefix, count, positions):
    files = sorted(prefix.parent.glob(prefix.name + ".layer*"))
    require([p.name for p in files] == [f"{prefix.name}.layer{i:02}" for i in range(count)],
            "missing or extra signed Q40 trace")
    results = []
    for i,path in enumerate(files):
        data = path.read_bytes()
        offset = 0
        for s in range(0,positions,8):
            b = min(8,positions-s)
            require(len(data) >= offset+16 and struct.unpack_from("<4I",data,offset) ==
                    (0x314c4650,s,b,4096), "malformed Q40 trace")
            offset += 16 + b*(680+4096*8)
        require(offset == len(data), "truncated or unaccounted trace payload")
        results.append({"layer":i, "gate":f"blk.{i}.ffn_gate.weight", "up":f"blk.{i}.ffn_up.weight",
                        "file":path.name, "sha256":hashlib.sha256(data).hexdigest(),
                        "positions":positions, "signed_q40_values":4096*positions})
    return results


def schedule():
    yield "short",4,0,True
    for name in POSITIONS:
        yield name,18,0,True
    # Each prompt sees each arm once per round. Six sequences distribute
    # start/end order across the arms and reverse comparison directions.
    orders = [(0,1,18,4),(4,18,1,0),(1,4,0,18),(18,0,4,1),(4,18,1,0),(0,1,18,4)]
    for k,order in enumerate(orders):
        for arm in order:
            yield ("short","storage")[k%2],arm,1+k//2,False
    for arm in (0,4,18,1):
        yield "holdout",arm,0,False


def run(out, oracle, name, depth, rnd, audit):
    require(CLOCK.read_text().strip()=="1333333", "board clock changed")
    env = {k:v for k,v in os.environ.items() if not k.startswith(
        ("PFL_", "KHH_", "KHC_", "GEMMA_", "LD_", "KV260_DOT","GGML_"))}
    env.update(KHH_ENABLE="1",KHH_VERIFY="0",GEMMA_SAMPLER="neon",GEMMA_POOL="pinned",GEMMA_POLL="0",
               GEMMA_BATCH_THREADS="3",GEMMA_FLASH="auto",GEMMA_UBATCH="128",PFL_ENABLE="1",
               PFL_TRANSPORT="dma",PFL_LAYERS=str(depth),PFL_VERIFY=str(int(audit)),
               LD_LIBRARY_PATH=f"{RT}:{GEN1}",LD_PRELOAD=f"{RT/'libpfl_project.so'}:{HEAD}")
    label = f"{rnd}-{name}-L{depth}" + ("-qualify" if audit else "")
    prefix = (out/(label+".trace")).resolve()
    if audit:
        env["PFL_TRACE"] = str(prefix)
    noise = sample()
    started = now()
    print("Starting",started,label,flush=True)
    stdout,stderr = out/(label+".json"),out/(label+".stderr")
    with stdout.open("x") as dst, stderr.open("x") as log:
        subprocess.run([str(CLIENT),str(MODEL),"3",oracle[name]["request"]["prompt"],"16"],env=env,
                       stdout=dst,stderr=log,timeout=360 if audit else 120,check=True)
    finished = now()
    raw = stderr.read_text()
    data = json.loads(stdout.read_text())
    expected = oracle[name]["response"]
    ids = data["output_ids"]
    require(len(data["prompt_ids"]) == expected["prompt_eval_count"] == POSITIONS[name] and
            data["prompt_ids"][0]==2 and data["prompt_ids"][1:]+ids == expected["context"] and
            expected["eval_count"]==len(ids)==16 and expected["done_reason"]=="length" and
            data["delivered_hex"]==expected["response"].encode().hex() and data["eog"] is False,
            "application token IDs or output bytes")
    require(data["threads"]==3 and 0<data["prefill_s"]<=data["ttft_s"]<data["elapsed_s"],"timing boundary")
    workers = events(raw,"GEMMA_POOL_WORKER")
    require(sorted(w["cpus"] for w in workers)==[0,1,2], "worker affinity")
    body = check_layers(raw,depth,POSITIONS[name],audit)
    traces = check_traces(prefix,len(body["actual_layers"]),POSITIONS[name]) if audit else []
    return dict(data,arm=f"L{depth}",requested_layers=depth,prompt=name,round=rnd,verified=audit,
                exact=True,started_at=started,finished_at=finished,host_before=noise,pool="pinned",poll=0,
                workers=workers,trace_files=traces,**body,**check_head(raw,ids))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bitstream"); parser.add_argument("out",type=Path)
    args = parser.parse_args()
    require(re.fullmatch(r"[0-9a-f]{64}",args.bitstream), "expected SHA-256")
    active = Path("/proc/device-tree/fpga-full/firmware-name").read_bytes().rstrip(b"\0")
    require(active == (FIRMWARE+".bit.bin").encode(),"active overlay")
    bit = CAMPAIGN/"package"/FIRMWARE/(FIRMWARE+".bit.bin")
    require(digest(bit)==args.bitstream, "staged image differs")
    require(CLOCK.with_name("scaling_governor").read_text().strip()=="userspace", "CPU governor")
    libs = [RT/k for k in ("libggml-cpu.so","libllama.so","libpfl_project.so")]
    for key in ("libggml-base.so","libggml.so"):
        libs.append(RT/key if (RT/key).is_file() else GEN1/key)
    inputs = [MODEL,CLIENT,HEAD,*libs,BULK/"ollama.json",BULK/"holdout.json",
              CAMPAIGN/"driver/pfl1.ko",BULK/"fullhead/driver/khh.ko",GEN1/"check_transport",
              Path(__file__).resolve(),CAMPAIGN/"noise.py"]
    software = {str(f.relative_to(BASE)):digest(f) for f in inputs}
    for path in inputs:
        if path.name in DIGESTS:
            require(software[str(path.relative_to(BASE))]==DIGESTS[path.name],"digest mismatch for "+str(path))
    oracle = json.loads((BULK/"ollama.json").read_text())["prompts"]
    oracle["holdout"] = json.loads((BULK/"holdout.json").read_text())
    args.out.mkdir()
    meta = dict(begin=now(),firmware_sha256=args.bitstream,model_sha256=DIGESTS["model.gguf"],
                cpu_khz=CLOCK.read_text().strip(),software=software,plan=list(schedule()),
                scope="full Gemma local prompt-to-delivery; qualification and held-out timing excluded from primary")
    manifest=args.out/"manifest.json"
    manifest.write_text(json.dumps(meta,indent=2)+"\n")
    with (args.out/"runs.jsonl").open("x") as f:
        for job in schedule():
            f.write(json.dumps(run(args.out,oracle,*job))+"\n")
            f.flush()
    meta["end"]=now()
    manifest.write_text(json.dumps(meta,indent=2)+"\n")


if __name__=="__main__":
    main()
