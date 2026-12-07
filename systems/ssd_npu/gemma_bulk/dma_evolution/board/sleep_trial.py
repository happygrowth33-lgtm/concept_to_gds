"""One-image paired 16-token application test with real head and optional real prefill FFN."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess

p=argparse.ArgumentParser()
p.add_argument("bitstream")
p.add_argument("out",type=Path)
args=p.parse_args()
live=Path("/home/ubuntu/gemma-kv260/live-ffn-v1")
bulk=live.parent/"bulk-v1"
model=live.parent/"model.gguf"
rt=Path(__file__).resolve().parent/"sleep-runtime"
lib=live/"libpfl_project.so"
head=bulk/"libkhh_user.so"
client=live/"profiler/affinity_client"
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def require(cond,msg):
    if not cond: raise ValueError(msg)
def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()
def logs(raw,key):
    records=[]
    for line in raw.splitlines():
        if line.startswith(key+" "):
            item={}
            for entry in line.split()[1:]:
                k,v=entry.split("=",1)
                item[k]=int(v) if v.isdecimal() else v
            records.append(item)
    return records
require(sha(model)=="e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881","model digest failed")
require(Path("/proc/device-tree/fpga-full/firmware-name").read_bytes().rstrip(b"\0")==b"kv260-head-prefill.bit.bin","active image mismatch")
require(len(args.bitstream)==64 and sha(live/"package/kv260-head-prefill/kv260-head-prefill.bit.bin")==args.bitstream,"staged image differs")
clock=Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
require(clock.with_name("scaling_governor").read_text().strip()=="userspace","CPU governor changed")
inputs=[client,rt/"client",*sorted(rt.glob("*.so")),lib,head,live/"pfl1_driver/pfl1.ko",bulk/"fullhead/driver/khh.ko",
        bulk/"ollama.json",bulk/"holdout.json",Path(__file__)]
oracle=json.loads((bulk/"ollama.json").read_text())["prompts"]
oracle["holdout"]=json.loads((bulk/"holdout.json").read_text())
args.out.mkdir()
meta=dict(begin=stamp(),firmware_sha256=args.bitstream,model_sha256=sha(model),
          cpu_khz=clock.read_text().strip(),software={str(f.relative_to(live.parent)):sha(f) for f in inputs})
(args.out/"manifest.json").write_text(json.dumps(meta,indent=2)+"\n")
def run(name,arm,rnd,verify):
    require(clock.read_text().strip()=="1333333","CPU frequency changed")
    env={k:v for k,v in os.environ.items() if not k.startswith(("PFL_","KHH_","GEMMA_","KHC_","LD_PRELOAD","KV260_DOT"))}
    env.update(KHH_ENABLE="1",KHH_VERIFY="0",GEMMA_SAMPLER="neon",GEMMA_POOL="pinned",GEMMA_POLL="0",GEMMA_BATCH_THREADS="3",GEMMA_FLASH="auto",
               GEMMA_UBATCH="128",LD_LIBRARY_PATH=str(rt),LD_PRELOAD=f"{lib}:{head}",
               PFL_ENABLE="1",PFL_SLEEP_BARRIER=str(int(arm=="sleep")),PFL_VERIFY=str(int(verify)))
    if verify: env["PFL_TRACE"]=str(args.out.resolve()/(name+".trace"))
    begin=stamp()
    label=f'{rnd}-{name}-{arm}'+("-qualify" if verify else "")
    print("Starting",begin,label,flush=True)
    err=args.out/(label+".stderr")
    stdout=args.out/(label+".json")
    with err.open("x") as log, stdout.open("x") as rawout:
        rc=subprocess.run([str(client),str(model),"3",oracle[name]["request"]["prompt"],"16"],env=env,
                          stdout=rawout,stderr=log,timeout=240 if verify else 100).returncode
    raw=err.read_text()
    require(rc==0 and "PFL_FAIL" not in raw,"model execution failed "+label)
    model_out=json.loads(stdout.read_text())
    workers=logs(raw,"GEMMA_POOL_WORKER")
    require(len(workers)==3 and sorted(x["cpus"] for x in workers)==[0,1,2], "worker mask")
    n=len(model_out["prompt_ids"])
    require(0<model_out["prefill_s"]<=model_out["ttft_s"]<model_out["elapsed_s"] and model_out["threads"]==3
            and not model_out["eog"] and len(model_out["output_ids"])==16,"application boundary")
    response=oracle[name]["response"]
    require(model_out["prompt_ids"][0]==2 and model_out["prompt_ids"][1:]+model_out["output_ids"]==response["context"]
            and model_out["delivered_hex"]==response["response"].encode().hex(),"oracle mismatch")
    dma=logs(raw,"KHH_DMA")
    hooks=logs(raw,"KHH_HOOK")
    decisions=logs(raw,"KHH_DECISION")
    phase_counts=(("warmup",1),("prefill",1),("decode",15))
    require([x["phase"] for x in dma]==[k for k,_ in phase_counts] and
            [x["phase"] for x in hooks]==[k for k,_ in phase_counts],"head summary sequence")
    phases={x["phase"]:x for x in dma}
    head_dec={x["phase"]:x for x in hooks}
    for phase,calls in phase_counts:
        f=phases[phase];g=head_dec[phase]
        require(f["calls"]==g["calls"]==g["certified"]==calls and f["rows"]==262144*calls
                and f["bytes"]==178259296*calls and f["cycles"]>0 and g["errors"]==g["fallback"]==0,
                "KHH1 incomplete")
    require([x["phase"] for x in decisions]==[k for k,ncalls in phase_counts for _ in range(ncalls)] and
            [x["token"] for x in decisions[1:]]==model_out["output_ids"],"head tokens/sequence")
    launches=logs(raw,"PFL_LAUNCH");apply=logs(raw,"PFL_APPLY");native=logs(raw,"PFL_NATIVE")
    expected=set(("gate","up"))
    if arm in ("spin","sleep"):
        require(not native and [x["first"] for x in launches]==list(range(0,n,8)),"wrong launch sequence")
        require(len(apply)==2 and {v["role"] for v in apply}==expected and [x["same_pair"] for x in apply]==[0,1] and all(x["positions"]==n and x["returned"]==2048*n and x["native_skipped"]==1 for x in apply),"wrong native bypass")
        for x in launches:
            b=min(8,n-x["first"])
            require(x["backend"]=="physical" and (x["batch"],x["rows"],x["outputs"],x["checked"],x["flags"])==
                    (b,4096,4096*b,4096*b if verify else 0,0),"wrong result geometry/qualification")
            require((x["bytes"],x["act_beats"],x["weight_beats"],x["result_bytes"],x["result_words"])==
                    (b*688+4096*680,b*43,4096*680//16,b*4096*8,b*4096*2),"MMIO/DMA count mismatch")
            require(x["cycles"]>0 and 0<x["device_ns"] and 0<x["return_ns"] and 0<x["kernel_ns"]<=x["ioctl_ns"]<=x["submit_ns"],"wrong timing window")
    else:
        require(not launches and not apply and len(native)==2 and {x["role"] for x in native}==expected
                and all(x["native_skipped"]==0 and x["positions"]==n for x in native),"KHH-only baseline")
    barriers=logs(raw,"PFL_BARRIER")
    require([(v["role"],v["mode"],v["workers"]) for v in barriers]==[(x["role"],arm,3) for x in apply], "barrier mode/roles/team mismatch")
    return dict(model_out,barriers=barriers,arm=arm,prompt=name,round=rnd,verified=verify,started_at=begin,finished_at=stamp(),
                exact=True,pfl_launch=launches,pfl_apply=apply,pfl_native=native,head_dma=phases,head_decision=head_dec,head_token_decisions=decisions,pool="pinned",poll=0)
with (args.out/"runs.jsonl").open("x") as f:
    f.write(json.dumps(run("short","sleep",0,True))+"\n");f.flush()
    for rnd in (1,2,3):
        for i,name in enumerate(("short","storage")):
            for arm in (("spin","sleep") if (rnd+i)%2 else ("sleep","spin")):
                f.write(json.dumps(run(name,arm,rnd,False))+"\n");f.flush()
    for name in ("storage","holdout"):
        f.write(json.dumps(run(name,"sleep",0,True))+"\n");f.flush()
    for arm in ("spin","sleep"):
        f.write(json.dumps(run("holdout",arm,0,False))+"\n");f.flush()
meta["end"]=stamp()
(args.out/"manifest.json").write_text(json.dumps(meta,indent=2)+"\n")
