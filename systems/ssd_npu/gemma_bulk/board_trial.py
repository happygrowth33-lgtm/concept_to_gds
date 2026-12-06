"""Three-arm KHC1 Gemma trial. The full three-arm rotations include a separate frozen CPU library."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
from head_ports import validate_ports, validate_staging

p=argparse.ArgumentParser()
p.add_argument("--kind",choices=("KHC1","KHH1","KHH2"),default="KHC1")
p.add_argument("--out",type=Path,required=True)
p.add_argument("--bitstream-sha256",required=True)
args=p.parse_args()
if len(args.bitstream_sha256)!=64 or any(c not in "0123456789abcdef" for c in args.bitstream_sha256):
    p.error("expected exact loaded bitstream digest")
root=Path(__file__).resolve().parent
model=root.parent/"model.gguf"
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
if digest(model)!="e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881":
    raise RuntimeError("model digest mismatch")
args.out.mkdir(parents=True,exist_ok=False)
cpu=root.parent/"evolution-v1/a53"
is_head = args.kind in ("KHH1", "KHH2")
four_port = args.kind == "KHH2"
head_bytes = 178260672 if four_port else 178259296
head_root = "fullhead4" if four_port else "fullhead"
patched=root/args.kind.lower()
prefix="KHH" if is_head else "KHC"
plugin=root/("libkhh2_user.so" if four_port else "lib"+prefix.lower()+"_user.so")
frozen=json.loads((root/"binary-manifest.json").read_text())["a53"]
if {q.name:digest(q) for q in [cpu/"client",*sorted(cpu.glob("*.so"))]} != frozen:
    raise RuntimeError("external CPU binary identity mismatch")
oracle=json.loads((root/"ollama.json").read_text())["prompts"]
oracle["holdout"]=json.loads((root/"holdout.json").read_text())
clock=Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
if clock.with_name("scaling_governor").read_text().strip()!="userspace": raise RuntimeError("wrong governor")
module_name = {"KHC1": "driver/khb.ko", "KHH1": "fullhead/driver/khh.ko", "KHH2": "fullhead4/driver/khh2.ko"}[args.kind]
amps=[cpu/"client",*sorted(cpu.glob("*.so")),patched/"client",*sorted(patched.glob("*.so")),plugin,root/"ollama.json",root/"holdout.json",root/"board_trial.py",root/"head_ports.py",root/"bw",
      root/module_name,root/"driver/khb_quiescent",
      root/(head_root+"/user/check_small" if is_head else "driver/khb_negative")]
def state():
    sensors=list(Path("/sys/class/thermal").glob("thermal_zone*/temp"))
    return dict(time=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                cpu_khz=int(clock.read_text()),governor=clock.with_name("scaling_governor").read_text().strip(),
                thermal_millideg={str(f):int(f.read_text()) for f in sensors if os.access(f,os.R_OK)})
meta=dict(before=state(),kind=args.kind,board=Path("/sys/firmware/devicetree/base/model").read_text().strip("\0"),
          bitstream_sha256=args.bitstream_sha256,artifact_sha256={str(f.relative_to(root.parent)):digest(f) for f in amps})
(args.out/"manifest.json").write_text(json.dumps(meta,indent=2)+"\n")

def counters(stderr, key):
    out={}
    for line in stderr.splitlines():
        if not line.startswith(key+" "): continue
        data=dict(x.split("=",1) for x in line.split()[1:])
        phase=data.pop("phase")
        if phase in out: raise ValueError("duplicate phase")
        out[phase]={k:(int(v) if v.isdecimal() else v) for k,v in data.items()}
    return out

def measure(arm,rnd,name,verify=False):
    if clock.read_text().strip()!="1333333": raise RuntimeError("CPU clock changed")
    rt=cpu if arm=="external_cpu" else patched
    env={k:v for k,v in os.environ.items() if not k.startswith(("KHC_", "KHH_", "GEMMA_", "KV260_DOT", "LD_PRELOAD"))}
    env.update(LD_LIBRARY_PATH=str(rt),GEMMA_SAMPLER="neon",GEMMA_BATCH_THREADS="4",
               GEMMA_FLASH="auto",GEMMA_UBATCH="128")
    if arm=="pl":
        env.update({"LD_PRELOAD":str(plugin),prefix+"_ENABLE":"1",prefix+"_VERIFY":"1" if verify else "0"})
    prompt=oracle[name]["request"]["prompt"]
    proc=subprocess.run([str(rt/"client"),str(model),"4",prompt,"16"],env=env,capture_output=True,text=True,timeout=90)
    label=("qualify" if verify else str(rnd))+"-"+arm+"-"+name
    (args.out/(label+".stderr")).write_text(proc.stderr)
    if proc.returncode: raise RuntimeError(label+" failed: "+proc.stderr[-700:])
    item=json.loads(proc.stdout)
    ref=oracle[name]["response"]
    if (not (0<item["prefill_s"]<=item["ttft_s"]<item["elapsed_s"]) or item["eog"] or item["threads"]!=4 or len(item["output_ids"])!=16 or item["prompt_ids"][0]!=2 or
        ref["context"]!=item["prompt_ids"][1:]+item["output_ids"] or ref["response"].encode().hex()!=item["delivered_hex"]):
        raise RuntimeError("independent token or bytes mismatch: "+label)
    h=counters(proc.stderr,"KHH_HOOK" if is_head else "KHC1_HOOK");d=counters(proc.stderr,prefix+"_DMA")
    stage=[ln for ln in proc.stderr.splitlines() if ln.startswith("KHH_STAGE ")]
    if is_head and arm=="pl":
        if len(stage)!=1 or "unique_weight_bytes=178257920 " not in stage[0] or f"layout_bytes={head_bytes} " not in stage[0]:
            raise RuntimeError("weight cache staging mismatch")
        if four_port:
            validate_staging(stage[0])
    for phase,num in [("warmup",1),("prefill",1),("decode",15)]:
        if arm=="pl" and is_head:
            a,b=h[phase],d[phase]
            if (a["calls"]!=num or a["certified"]+a["fallback"]!=num or a["errors"]!=0 or
                a["checked"]!=(a["certified"] if verify else 0) or b["calls"]!=num or
                b["bytes"]!=head_bytes*num or b["rows"]!=262144*num or min(b["cycles"],b["ioctl_ns"])<=0):
                raise RuntimeError("invalid full-head hardware counters: "+label)
            if four_port:
                validate_ports(b, num)
        elif arm=="pl":
            a,b=h[phase],d[phase]
            if (a["tensor"] not in ("token_embd.weight","output.weight") or
                (a["K"],a["N"],a["row"],a["rows"],a["blocks"],a["verified_rows"])!=(640,262144,0,num,20*num,num if verify else 0)
                or a["wall_ns"]<=0 or (b["calls"],b["bytes"],b["blocks"])!=(num,1280*num,20*num) or
                min(b["cycles"],b["ioctl_ns"])<=0):
                raise RuntimeError("invalid phase counters: "+label)
        elif h or d: raise RuntimeError("CPU control reported PL work")
    return dict(item,arm=arm,round=rnd,prompt=name,verified_native=verify,oracle_pass=True,hook=h,dma=d,staging=stage,
                finished_at=datetime.datetime.now(datetime.timezone.utc).isoformat())

q=measure("pl",0,"short",verify=True)
(args.out/"qualification.json").write_text(json.dumps(q,indent=2)+"\n")
arms=["external_cpu","control","pl"]
with (args.out/"runs.jsonl").open("w") as out:
    for rnd in range(1,4):
        for i,name in enumerate(["short","storage"]):
            offset=(rnd-1+i)%3
            for arm in arms[offset:]+arms[:offset]:
                row=measure(arm,rnd,name)
                out.write(json.dumps(row,separators=(",",":"))+"\n");out.flush()
    for arm in arms:
        out.write(json.dumps(measure(arm,0,"holdout"),separators=(",",":"))+"\n")

meta["after"]=state()
(args.out/"manifest.json").write_text(json.dumps(meta,indent=2)+"\n")
