"""Gen3 same-image four-arm KV260 factorial. Replay with --audit RESULTS GGUF GEN3_SPEC ORACLES."""
import argparse
import ctypes
import datetime
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

MODEL = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
SOURCE = "241c722aff7c36df6baec5e341cd80a3c33f8e46"
ARCHIVE = "7d49c660341e9144ffa4f9abd6b23a41a773a2710a27e63990061534ace891a1"
DSOS = {"libggml-cpu.so":"615b92685fc966d2cb362a09fa9461d0ac5e6518d2a220adc40b171fa1833190",
        "libllama.so":"f14f6a4f972a3fb527d7e677bfda17ed6ac447fbb169df98918c19a2bd603eca",
        "libpfl_project.so":"dac92b0dfdca27a12d793b6c47e88c46a6790a6e5d92d3a172730b63706f36d2"}
ORACLES = {"ollama.json":"7b613736c5a13d3abbb8983e87661b55bb9f404a45558d3c5c19fea908593957",
           "holdout.json":"9d7d80868ab35f613b1b18cc8c60abf6de61f40c37f6ca6ed209fe8ac6992ecd"}
POSITIONS = {"short":6,"storage":28,"holdout":19}
ARMS = ((0,"scalar"),(18,"scalar"),(0,"neon"),(18,"neon"))
# Balanced Williams design: each arm occurs once in each slot, each ordered pair once.
ORDERS = ((0,1,3,2),(1,2,0,3),(2,3,1,0),(3,0,2,1))
HEAD_PHASE = (("warmup",1),("prefill",1),("decode",15))


def require(flag, explanation):
    if not flag:
        raise ValueError(explanation)


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(2**20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def read_json(path):
    return json.loads(path.read_text())


def signed_oracles(path):
    for name,digest in ORACLES.items():
        require(sha(path/name)==digest, "oracle identity "+name)
    return {**read_json(path/"ollama.json")["prompts"],"holdout":read_json(path/"holdout.json")}


def parse(raw, name):
    records = []
    for line in raw.splitlines():
        if line.startswith(name+" "):
            item = {}
            for part in line.split()[1:]:
                key,value=part.split("=",1)
                require(key not in item, "duplicate field "+name)
                item[key] = int(value) if value.lstrip("-").isdigit() else value
            records.append(item)
    return records


def events(out,oracle,raw,positions,qkv,converter,qualify):
    require("PFL_FAIL" not in raw and not parse(raw,"PFL_NATIVE"), "hardware failure/fallback")
    fields=out["prompt_ids"],out["output_ids"]
    response=oracle["response"]
    require(fields[0]==[2,*response["context"][:-16]] and fields[1]==response["context"][-16:]
            and positions==len(fields[0]) and response["eval_count"]==len(fields[1])==16
            and out["delivered_hex"]==response["response"].encode().hex() and out["eog"] is False,
            "token oracle")
    require(0<out["prefill_s"]<=out["ttft_s"]<out["elapsed_s"] and out["threads"]==3,"timing boundary")
    workers=parse(raw,"GEMMA_POOL_WORKER")
    pool=parse(raw,"GEMMA_POOL")
    require(len(pool)==1 and pool[0]["mode"]=="pinned" and pool[0]["members"]==pool[0]["checked"]==3
            and pool[0]["poll"]==0 and sorted(v["cpus"] for v in workers)==[0,1,2]
            and len({v["tid"] for v in workers})==3, "worker identity")
    for key in ("KHH_DMA","KHH_HOOK"):
        rows=parse(raw,key)
        require([v["phase"] for v in rows]==[name for name,_ in HEAD_PHASE], "head phase "+key)
        for v,(_,calls) in zip(rows,HEAD_PHASE):
            require(v["calls"]==calls, "head call count")
            if key=="KHH_HOOK":
                require(v["certified"]==calls and v["errors"]==v["fallback"]==0, "head certificate")
            else:
                require(v["rows"]==262144*calls and v["bytes"]==178259296*calls and v["cycles"]>0
                        and v["flagged_calls"]==0,"head coverage")
    head=parse(raw,"KHH_DECISION")
    require([v["phase"] for v in head]==[p for p,n in HEAD_PHASE for _ in range(n)] and
            [v["token"] for v in head[1:]]==fields[1], "head token schedule")
    for v in head:
        require(0<=v["first"]==v["token"]<262144 and 0<=v["second"]<262144 and v["first"]!=v["second"]
                and v["radius_q40"]>=0 and v["lead_q40"]-v["runner_q40"]>2*v["radius_q40"],
                "head score separation")
    summary={}
    for key,layers,rows,roles in (("PFL",17,4096,{"gate":2048,"up":2048}),
                                 ("QKV",qkv,1536,{"q":1024,"k":256,"v":256})):
        ops=parse(raw,key+"_LAUNCH")
        schedule=[(layer,first,min(8,positions-first)) for layer in range(layers)
                  for first in range(0,positions,8)]
        actual=[(r["layer"],r["first"],r["batch"]) for r in ops]
        require(actual==schedule, "launch count/order "+key)
        returns=parse(raw,"PFL_RETURN") if key=="PFL" else []
        if key=="PFL":
            require([(r["layer"],r["first"],r["batch"]) for r in returns]==schedule,"FFN receipts")
        for i,v in enumerate(ops):
            b=v["batch"]
            payload=b*rows*8
            require(v["backend"]=="physical" and v["converter"]==converter and v["flags"]==0 and
                    v["rows"]==rows and v["bytes"]==rows*680+b*688 and v["cycles"]>0 and v["ioctl_ns"]>0,
                    key+" descriptor")
            ret=v
            if key=="PFL":
                ret=returns[i]
                require(ret["transport"]=="dma" and ret["write_fault"]==ret["pio_words"]==0 and
                        v["result_words"]==0 and v["result_bytes"]==payload and v["outputs"]==rows*b
                        and v["act_beats"]==43*b and v["weight_beats"]==680*rows//16
                        and v["checked"]==(b*rows if qualify else 0), "FFN transport/counts")
            require(ret["write_bytes"]==payload and (payload+255)//256<=ret["b_responses"]<=payload//16,
                    key+" AXI write completion")
        apply=parse(raw,key+"_APPLY")
        expected=[(l,name) for l in range(layers) for name in roles]
        require(sorted((v["layer"],v["role"]) for v in apply)==sorted(expected),key+" role coverage")
        for l in range(layers):
            pending=7
            for j,v in enumerate(r for r in apply if r["layer"]==l):
                role=v["role"]
                require(v["positions"]==positions and v["native_skipped"]==1,key+" native bypass")
                if key=="PFL":
                    require(v["same_pair"]==j and v["returned"]==positions*roles[role],"FFN pair")
                else:
                    pending &= ~(1<<("q","k","v").index(role))
                    require(v["rows"]==roles[role] and v["pending"]==pending,"QKV pending")
        summary[key]={"tiles":len(ops),"signed_outputs":layers*positions*rows,
                      "cycles":sum(v["cycles"] for v in ops),"ioctl_ns":sum(v["ioctl_ns"] for v in ops),
                      "convert_ns":sum(v["convert_ns"] for v in ops)}
    return summary


def schedule():
    # Qualification uses the union of all executed rows; the disabled QKV arm has identical FFN geometry.
    for name in POSITIONS:
        for converter in ("scalar","neon"):
            yield 0,name,18,converter,True
    for rnd in range(1,5):
        for i,name in enumerate(("short","storage")):
            for code in ORDERS[(rnd-1+2*i)%4]:
                yield rnd,name,*ARMS[code],False
    for qkv,converter in ARMS:
        yield 0,"holdout",qkv,converter,False


def label(rnd,name,qkv,converter,qualify):
    return f"{rnd}-{name}-q{qkv}-{converter}"+("-qualify" if qualify else "")


def collect(bit,outdir):
    from noise import sample
    campaign=Path(__file__).resolve().parent
    home=Path("/home/ubuntu/gemma-kv260")
    bulk=home/"bulk-v1"
    rt=campaign/"runtime-gen3"
    model=home/"model.gguf"
    client=home/"live-ffn-v1/profiler/affinity_client"
    head=bulk/"libkhh_user.so"
    image=campaign/"package/kv260-head-prefill-dma/kv260-head-prefill-dma.bit.bin"
    oracle=signed_oracles(bulk)
    inputs={rt/k:v for k,v in DSOS.items()}
    inputs.update({model:MODEL,client:"0a0e6fbe4c6392491b3c685a2ee746e34ef88f0bea3e5a28a19d73dc58387772",
                   head:"04bbe9a4ca1841b6e24dba07bfcd3a6ff2760a33a18cad0f98bb99653507ad3c",
                   campaign/"downloads/gen3.tgz":ARCHIVE,image:bit})
    gen1=campaign/"runtime-gen1"
    for name,digest in {"libggml-base.so":"fb052f040b8576ab2b48dc71d804416041a0d366918baf6f073ebfcbb4f6ea1f",
                        "libggml.so":"0758b3beb6eb627fafd8c0c188c54d3e14b268355480f4c7b36e057e7cb27130"}.items():
        inputs[rt/name if (rt/name).is_file() else gen1/name]=digest
    for path,digest in inputs.items():
        require(sha(path)==digest,"input identity "+str(path))
    require(Path("/proc/device-tree/fpga-full/firmware-name").read_bytes().rstrip(b"\0")==image.name.encode(),
            "firmware name")
    freq=Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
    require(freq.with_name("scaling_governor").read_text().strip()=="userspace","governor")
    outdir.mkdir()
    record=dict(source=SOURCE,begin=now(),program_sha256=sha(Path(__file__)),inputs={str(k):v for k,v in inputs.items()},
                common_software={str(path):sha(path) for path in (gen1/"check_transport",campaign/"driver/pfl1.ko",bulk/"fullhead/driver/khh.ko",campaign/"noise.py")},
                oracles=ORACLES,timed_rounds=4,oracle_replay_pending=True)
    manifest=outdir/"manifest.json"
    manifest.write_text(json.dumps(record,indent=2)+"\n")
    with (outdir/"runs.jsonl").open("x") as runs:
        for rnd,name,qkv,converter,qualify in schedule():
            tag=label(rnd,name,qkv,converter,qualify)
            require(freq.read_text().strip()=="1333333","CPU frequency")
            env={k:v for k,v in os.environ.items() if not k.startswith(
                 ("PFL_","GEMMA_","KHH_","KHC_","KV260_DOT","LD_","GGML_"))}
            env.update(KHH_ENABLE="1",KHH_VERIFY="0",GEMMA_SAMPLER="neon",GEMMA_POOL="pinned",GEMMA_POLL="0",
                       GEMMA_BATCH_THREADS="3",GEMMA_FLASH="auto",GEMMA_UBATCH="128",LD_LIBRARY_PATH=f"{rt}:{gen1}",
                       LD_PRELOAD=f"{rt}/libpfl_project.so:{head}",PFL_ENABLE="1",PFL_TRANSPORT="dma",
                       PFL_LAYERS="18",PFL_QKV_LAYERS=str(qkv),PFL_CONVERT=converter,PFL_VERIFY=str(int(qualify)))
            if qualify:
                env["PFL_TRACE"]=str(outdir.resolve()/(tag+".trace"))
            noise=sample()
            start=now()
            print("Starting",start,tag,flush=True)
            err=outdir/(tag+".stderr")
            stdout=outdir/(tag+".json")
            with err.open("x") as log, stdout.open("x") as out:
                subprocess.run([str(client),str(model),"3",oracle[name]["request"]["prompt"],"16"], env=env,
                               stdout=out,stderr=log,timeout=300 if qualify else 120,check=True)
            result=read_json(stdout)
            checked=events(result,oracle[name],err.read_text(),POSITIONS[name],qkv,converter,qualify)
            runs.write(json.dumps(dict(result,arm=f"q{qkv}-{converter}",round=rnd,prompt=name,qkv_layers=qkv,
                    converter=converter,qualify=qualify,host_before=noise,started_at=start,finished_at=now(),
                    stderr_sha256=sha(err),stdout_sha256=sha(stdout),counts=checked))+"\n")
            runs.flush()
    record["end"]=now()
    manifest.write_text(json.dumps(record,indent=2)+"\n")


def offline(outdir,model,source,oracle_dir):
    """Independently validate every archived raw request and recompute audit-phase signed Q40 results."""
    oracle=signed_oracles(oracle_dir)
    require(sha(model)==MODEL,"wrong offline model")
    evidence=[json.loads(s) for s in (outdir/"runs.jsonl").read_text().splitlines()]
    plan=list(schedule())
    require(len(evidence)==len(plan),"incomplete run schedule")
    for name,digest in {"independent_scores.c":"191271d5d28f73edffc0271e194f5836ab549ac1f52ac13a6fcde4389355974d",
                        "weights.json":"5cc755a590d4da185eb45f4c2e472fdd0162b3982d1ccf13caed905c94a631b3",
                        "qkv_weights.json":"aa524786a233b946736b1efc29c99af257e2a40e307af5b41d58e8cde840c465"}.items():
        require(sha(source/name)==digest,"independent audit source identity "+name)
    weights={}
    with model.open("rb") as f:
        for stem,g in (("weights","layer"),("qkv_weights","qkv")):
            for t in read_json(source/(stem+".json"))["tensors"]:
                f.seek(t["offset"])
                data=f.read(t["bytes"])
                require(hashlib.sha256(data).hexdigest()==t["sha256"],"weight tensor digest")
                layer=int(t["name"].split(".")[1])
                weights.setdefault((g,layer),[]).append((t["dims"][1],data))
    with tempfile.TemporaryDirectory() as tmp:
        lib=Path(tmp)/"oracle.so"
        subprocess.run(["cc","-O3","-fno-fast-math","-fPIC","-shared",str(source/"independent_scores.c"),
                        "-o",str(lib),"-lm"], check=True)
        check=ctypes.CDLL(str(lib)).check_rows
        check.argtypes=[ctypes.c_void_p]*3+[ctypes.c_int]*2
        counts={"layer":0,"qkv":0}
        trace_hashes={}
        for (rnd,name,qkv,mode,qualify),data in zip(plan,evidence):
            tag=label(rnd,name,qkv,mode,qualify)
            err=outdir/(tag+".stderr")
            stdout=outdir/(tag+".json")
            require((rnd,name,qkv,mode,qualify)==tuple(data[k] for k in
                    ("round","prompt","qkv_layers","converter","qualify")),"run identity/order")
            require(sha(err)==data["stderr_sha256"] and sha(stdout)==data["stdout_sha256"],"raw log digest")
            raw=read_json(stdout)
            require(all(raw[k]==data[k] for k in raw),"archived result differs")
            stats=events(raw,oracle[name],err.read_text(),POSITIONS[name],qkv,mode,qualify)
            require(stats==data["counts"],"logged counter summary")
            if not qualify:
                continue
            trace_names=[]
            n=POSITIONS[name]
            for group,layers,rows,magic in (("layer",17,4096,0x314c4650),("qkv",qkv,1536,0x33564b51)):
                for l in range(layers):
                    path=outdir/f"{tag}.trace.{group}{l:02d}"
                    trace_names.append(path.name)
                    with path.open("rb") as f:
                        for first in range(0,n,8):
                            b=min(8,n-first)
                            require(struct.unpack("<4I",f.read(16))==(magic,first,b,rows),"trace header")
                            act=f.read(b*680)
                            require(len(act)==b*680,"truncated activations")
                            for width,w in weights[group,l]:
                                scores=f.read(b*width*8)
                                require(len(scores)==b*width*8 and check(act,w,scores,b,width)==0,
                                        "signed Q40 mismatch "+path.name)
                                counts[group]+=b*width
                        require(f.read(1)==b"","extra trace bytes")
                    trace_hashes[path.name]=sha(path)
            require(sorted(trace_names)==sorted(p.name for p in outdir.glob(tag+".trace.*")),"extra trace files")
        print(json.dumps(dict(raw_requests=len(evidence),signed_q40_checked=counts,
                         oracle_source_sha256=sha(source/"independent_scores.c"),trace_sha256=trace_hashes),indent=2))


if __name__=="__main__":
    if sys.argv[1:2]==["--audit"]:
        ap=argparse.ArgumentParser()
        for arg in ("results","gguf","source","oracles"):
            ap.add_argument(arg,type=Path)
        a=ap.parse_args(sys.argv[2:])
        offline(a.results,a.gguf,a.source,a.oracles)
    else:
        ap=argparse.ArgumentParser(description=__doc__)
        ap.add_argument("bitstream_sha256")
        ap.add_argument("out",type=Path)
        a=ap.parse_args()
        collect(a.bitstream_sha256,a.out)
