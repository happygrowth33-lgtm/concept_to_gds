"""Bounded unprivileged board acquisition for the Gemma Q8_0 PRG1 or four-worker BODY4 with KHH2 runtime."""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import time

ROOT = Path("/home/ubuntu/gemma-kv260")
BULK = ROOT / "bulk-v1"
RUNTIME = ROOT / "dma-evolve-v1/body4/runtime"
CLOCK = Path("/sys/devices/system/cpu/cpu0/cpufreq")
MODEL_SHA = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
BACKEND_SHA = "83451e2af0fbc378464c5eb981193035bad9f3a751311578d87ea9df17d52d58"
PROVIDER_SHA = {"fifth": "3d56571f3aabd09281eb58e73d983b04efcf0f4c1d5ebfb644f696b3d88fd260",
                "body4": "bd619424becce1aaa0229dd24826000a7937f089d0a048f4b9c585c7676415e4",
                "hybrid": "618d0325d55324794b222e5011285fdce3fbe66b210a41d3d67304b8053f7ca1"}
PROMPTS = {
    "short": (6, "52199bbb15bf547e38cb76c98dd47546d700f761f819cf069b09d028cb23fe2d"),
    "storage": (28, "6cd274950d8ff951f74fa0c1f19652df6c4884eb8011c4bc18e00ebe1f0a13f5"),
    "holdout": (19, "aa17b8dbd1e5f9f78e398e9163f98b9d865ebad20b08ca1b7dea18d91c910d36"),
}
ROLES = [("attn_q",640,1024), ("attn_k",640,256), ("attn_v",640,256),
         ("attn_output",1024,640), ("ffn_gate",640,2048), ("ffn_up",640,2048),
         ("ffn_down",2048,640)]
PHASES = [("warmup",1), ("prefill",1), ("decode",15)]
GLOBAL_CAP = 780
ARM_CAP = 120

def require(ok, message):
    if not ok:
        raise ValueError(message)

def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(2**20), b""):
            h.update(chunk)
    return h.hexdigest()

def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False)+"\n")
    tmp.replace(path)

def read_oracles(search, holdout):
    cases = json.loads(search.read_text())["prompts"]
    cases["holdout"] = json.loads(holdout.read_text())
    for name, (_, pin) in PROMPTS.items():
        case = cases[name]
        fields = [case["request"]["prompt"], case["response"]["context"], case["response"]["response"]]
        blob = json.dumps(fields, separators=(",",":"), ensure_ascii=False).encode()
        require(hashlib.sha256(blob).hexdigest()==pin, "oracle changed: "+name)
    return cases

def events(raw):
    for line in raw.splitlines():
        tag, _, rest = line.partition(" ")
        if tag.startswith(("FC_", "KHH_", "GEMMA_POOL_WORKER")):
            pairs = [word.split("=",1) for word in rest.split() if "=" in word]
            fields = {k: int(v) if v.removeprefix("-").isdecimal() else v for k,v in pairs}
            require(len(fields)==len(pairs), "duplicate field: "+line)
            yield tag, fields

def records(all_events, tag):
    return [r for kind,r in all_events if kind==tag]

def match(actual, expected):
    for field, value in expected.items():
        require(actual.get(field)==value, f"{field}: expected {value!r}, got {actual.get(field)!r} in {actual}")

def projections(n):
    for phase,calls in PHASES:
        for _ in range(calls):
            for layer in range(18):
                for role,k,rows in ROLES:
                    positions = n if phase=="prefill" else 1
                    if layer==17 and role.startswith("ffn_"):
                        positions=1
                    yield phase, f"blk.{layer}.{role}.weight", k, rows, positions

def body4_command(ordered, seq, name, k, rows):
    # Every frozen matrix divides into four equally sized contiguous shards.
    step = 34*(k//32)
    activation = (step+15)//16*16
    shard = rows//4
    require(rows%8==0, "unsupported four-way split")
    weight = (step*shard+15)//16*16
    responses = cycles = 0
    for port in range(4):
        tag,r = next(ordered,(None,{}))
        require(tag=="FC_BODY4_CHILD", "missing four-port child")
        match(r,dict(seq=seq,port=port,start=port*shard,rows=shard,act_read=activation,
                     weight_read=weight,input_bytes=activation+weight,output_bytes=8*shard))
        require(r["cycles"]>0 and (shard*8+255)//256<=r["b_responses"]<=shard//2,"child responses")
        cycles=max(cycles,r["cycles"])
        responses+=r["b_responses"]
    tag,r=next(ordered,(None,{}))
    require(tag=="FC_BODY4","missing collective completion")
    match(r,dict(seq=seq,tensor=name,blocks=k//32,rows=rows,mask=15,act_read=4*activation,
                 weight_read=4*weight,output_bytes=rows*8,input_stage_bytes=step*(rows+1)))
    require(r["stage_ns"]>=0 and r["command_ns"]>0 and r["read_ns"]>=0,"collective timing")
    return dict(input=4*(activation+weight),responses=responses,cycles=cycles,
                staging_ns=r["stage_ns"],copy_ns=r["read_ns"])

def check_body(all_events, n, verify, transport):
    # FC_DMA records for a tensor precede its retirement. No work may be lost,
    # added or moved between adjacent layers, tiles or graph executions.
    ordered = iter((tag,r) for tag,r in all_events if tag in ("FC_DMA","FC_PROJECTION","FC_HEAD","FC_BODY4","FC_BODY4_CHILD","FC_ROUTE","FC_CHECK"))
    totals = {phase:Counter() for phase,_ in PHASES}
    tile=1 if transport=="body4" else 8
    seq=0
    child_seq=0
    for index,(phase,name,k,rows,positions) in enumerate(projections(n),1):
        t = totals[phase]
        for start in range(0,positions,tile):
            seq+=1
            b = min(tile,positions-start)
            four = transport=="body4" or (transport=="hybrid" and b==1)
            child={}
            if four:
                child_seq+=1
                reported_name="join_next_FC_DMA" if transport=="hybrid" else name
                child=body4_command(ordered,child_seq,reported_name,k,rows)
            route={}
            if transport=="hybrid":
                tag,route=next(ordered,(None,{}))
                require(tag=="FC_ROUTE","missing router binding "+name)
                match(route,dict(seq=seq,route="four_b1" if four else "fifth_b8",batch=b,
                                 blocks=k//32,rows=rows,output_bytes=8*rows*b))
            tag, r = next(ordered, (None,{}))
            require(tag=="FC_DMA", "missing DMA receipt for "+name)
            step=34*(k//32)
            inp=((step+15)//16*16)*b + (rows*step+15)//16*16
            inp=child.get("input",inp)
            out=8*rows*b
            if route:
                match(r,dict(cycles=route["cycles"]))
            match(r,child)
            match(r,dict(name=name,B=b,rows=rows,blocks=k//32,input=inp,output=out))
            require((out+255)//256<=r["responses"]<=out//16 and r["cycles"]>0 and
                    r["ioctl_ns"]>0 and r["staging_ns"]>=0 and r["copy_ns"]>=0,
                    "DMA response/timing mismatch: "+name)
            t["four_b1" if four else "fifth_b8"]+=1
            t.update(commands=1,input_bytes=inp,output_bytes=out,cycles=r["cycles"],
                     staging_ns=r["staging_ns"],ioctl_ns=r["ioctl_ns"],copy_ns=r["copy_ns"])
        if verify:
            tag,r=next(ordered,(None,{}))
            require(tag=="FC_CHECK","missing sampled arithmetic check "+name)
            match(r,dict(tensor=name,positions=positions,rows_checked=3,samples=3*positions,errors=0))
        tag,r=next(ordered,(None,{}))
        require(tag=="FC_PROJECTION", "missing retirement for "+name)
        match(r,dict(tensor=name,K=k,rows=rows,positions=positions,transport="physical_body4" if transport=="body4" else "physical_prg",
                     commands=(positions+tile-1)//tile,native_fallback=0))
        t.update(projections=1)
        if index%126==0:
            tag,r=next(ordered,(None,{}))
            require(tag=="FC_HEAD" and r["weight"] in ("token_embd.weight","output.weight") and
                    r["implementation"]=="khh2_delegated_check_head_counters", "per-forward head boundary")
    require(next(ordered,None) is None, "extra or unrequested projection evidence")
    return totals

def check_head(all_events, outputs, verify):
    stage=records(all_events,"KHH_STAGE")
    require(len(stage)==1,"missing verified KHH2 staging")
    match(stage[0],dict(ports=4,unique_weight_bytes=178257920,layout_bytes=178260672,
                        weight_xor0="24a91349",weight_xor1="588fd2c3",weight_xor2="edbff11b",weight_xor3="eca2dde6"))
    receipts=records(all_events,"KHH_DMA")
    hooks=records(all_events,"KHH_HOOK")
    require(len(receipts)==len(hooks)==3,"head phase coverage")
    for (phase,calls),d,h in zip(PHASES,receipts,hooks):
        match(d, dict(phase=phase,calls=calls,bytes=178260672*calls,ports=4,rows=262144*calls,
                      macs=167772160*calls,flagged_calls=0))
        match(h, dict(phase=phase,calls=calls,certified=calls,checked=calls if verify else 0,
                      errors=0,fallback=0))
        for port in range(4):
            match(d,{f"bytes{port}":44565168*calls, f"beats{port}":2785323*calls,
                     f"rows{port}":65536*calls,f"flagged_calls{port}":0,f"flags_or{port}":0})
        require(d["cycles"]>0 and d["ioctl_ns"]>0, "head receipts")
    decisions=records(all_events,"KHH_DECISION")
    for r in decisions:
        require(0<=r["first"]<262144 and 0<=r["second"]<262144 and r["first"]!=r["second"] and
                r["first"]==r["token"] and r["radius_q40"]>=0 and
                r["lead_q40"]-r["runner_q40"]>2*r["radius_q40"], "head certificate margin")
    require([r["phase"] for r in decisions]==[ph for ph,num in PHASES for _ in range(num)]
            and [d["token"] for d in decisions[1:]]==outputs,"head token order")

def validate(raw, result, case, name, arm, transport):
    require(all(s not in raw for s in ("FC_FAIL","FC_BODY4_ERROR","KHH_FAIL","PFL_FAIL")), "runtime reported failure")
    ev=list(events(raw))
    cpus=records(ev,"GEMMA_POOL_WORKER")
    require(len(cpus)==3 and sorted(x["cpus"] for x in cpus)==[0,1,2], "three-worker affinity")
    n=PROMPTS[name][0]
    prompt,outputs=result["prompt_ids"],result["output_ids"]
    require(len(prompt)==n and prompt[0]==2 and len(outputs)==16 and result["eog"] is False,"workload shape")
    require(prompt[1:]+outputs==case["response"]["context"] and
            result["delivered_hex"]==case["response"]["response"].encode().hex(),"independent output mismatch")
    pre,ttft,elapsed=[result[k] for k in ("prefill_s","ttft_s","elapsed_s")]
    require(result["threads"]==3 and all(math.isfinite(x) for x in (pre,ttft,elapsed)) and
            0<pre<=ttft<elapsed,"timing boundary")
    require(not any(line.startswith(("PFL_LAUNCH ","PFL_APPLY ")) for line in raw.splitlines()),
            "unexpected PFL1 native path")
    body={}
    if arm in ("checked","prg"):
        body=check_body(ev,n,arm=="checked",transport)
        check_head(ev,outputs,arm=="checked")
    else:
        require(not any(tag.startswith("FC_") for tag,_ in ev),"CPU body control used FC")
        if arm=="head":
            check_head(ev,outputs,False)
        else:
            require(not any(tag in ("KHH_HOOK","KHH_DECISION","KHH_DMA","KHH_STAGE") for tag,_ in ev),"CPU control used head")
    return dict(tokens=16, elapsed_s=elapsed, app_tps=16/elapsed, decode_tps=15/(elapsed-ttft),
                prefill_s=pre,ttft_s=ttft,body=body)

def body_binding(transport):
    node = "kv260-prefill" if transport=="fifth" else "kv260-projection4"
    dev = Path("/sys/class/misc")/node/"device"
    require((Path("/dev")/node).is_char_device() and (dev/"driver").is_symlink(),
            "unbound physical body device")
    of = (dev/"of_node").resolve(strict=True)
    parent = of.parent
    address_cells = int.from_bytes((parent/"#address-cells").read_bytes(),"big")
    size_cells = int.from_bytes((parent/"#size-cells").read_bytes(),"big")
    require(address_cells in (1,2) and size_cells in (1,2),"invalid DT cells")
    stride=4*(address_cells+size_cells)
    raw=(of/"reg").read_bytes()
    expected=[0xa0300000] if transport=="fifth" else [0xa0100000+0x80000*i for i in range(4)]
    require(len(raw)==stride*len(expected),"wrong number of body apertures")
    for i,address in enumerate(expected):
        row=raw[i*stride:(i+1)*stride]
        require(int.from_bytes(row[:4*address_cells],"big")==address and
                int.from_bytes(row[4*address_cells:],"big")==0x80000,"body aperture mismatch")
    return dict(node=node,driver=(dev/"driver").resolve().name,apertures=expected)

def system_check(firmware):
    require(Path("/proc/device-tree/fpga-full/firmware-name").read_bytes().rstrip(b"\0").decode()==firmware.name,
            "loaded device-tree firmware name")
    require(Path("/sys/class/fpga_manager/fpga0/state").read_text().strip()=="operating", "FPGA manager")
    require((CLOCK/"scaling_governor").read_text().strip()=="userspace" and
            (CLOCK/"scaling_cur_freq").read_text().strip()=="1333333","CPU frequency/governor")

def schedule(mode, transports):
    for name in PROMPTS:
        yield name,"cpu",0,"native"
        for candidate in transports:
            yield name,"checked",0,candidate
        if mode=="smoke":
            return
    arms=["head",*transports]
    for rnd in range(1,4):
        for ix,name in enumerate(PROMPTS):
            offset=(rnd-1+ix)%len(arms)
            order=arms[offset:]+arms[:offset]
            if rnd==2:
                order=list(reversed(order))
            for arm in order:
                yield name,"head" if arm=="head" else "prg",rnd,arm

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("smoke","full"))
    p.add_argument("out",type=Path)
    p.add_argument("--transport",choices=("fifth","body4","hybrid","all"),default="all")
    p.add_argument("--model",type=Path,default=ROOT/"model.gguf")
    p.add_argument("--client",type=Path,default=ROOT/"live-ffn-v1/profiler/affinity_client")
    p.add_argument("--runtime",type=Path,default=RUNTIME,help="complete qualified runtime library directory")
    p.add_argument("--firmware",type=Path,required=True)
    p.add_argument("--fifth-module",type=Path)
    p.add_argument("--body4-module",type=Path)
    p.add_argument("--head-module",type=Path,required=True)
    p.add_argument("--head-lib",type=Path,default=BULK/"libkhh2_user.so")

    p.add_argument("--search",type=Path,default=BULK/"ollama.json")
    p.add_argument("--heldout",type=Path,default=BULK/"holdout.json")
    p.add_argument("--pins",type=Path,required=True,help="owner-approved JSON map of absolute input paths to SHA256")
    a=p.parse_args()
    candidates=list(PROVIDER_SHA) if a.transport=="all" else [a.transport]
    both="hybrid" in candidates
    paths={key:a.runtime/name for key,name in (("fifth","libprg_user.so"),("body4","libbody4_user.so"),
                                               ("hybrid","libfc_hybrid.so")) if both or key in candidates}
    modules={key:path for key,path in (("fifth",a.fifth_module),("body4",a.body4_module))
             if both or key in candidates}
    if not all(modules.values()):
        p.error("supply the kernel module path for each active hardware transport")
    deadline=time.monotonic()+GLOBAL_CAP
    a.out.mkdir()
    status=a.out/"status.json"
    progress=dict(state="partial",mode=a.mode,completed=[],transport=a.transport,global_cap_s=GLOBAL_CAP)
    write_json(status,progress)
    try:
        require(a.firmware.name=="kv260-head4-body4-prefill.bit.bin", "incorrect release firmware")
        pins=json.loads(a.pins.read_text())
        libs=sorted(a.runtime.glob("*.so*"))
        require(a.runtime.joinpath("libggml-cpu.so").is_file() and libs,"missing CPU backend")
        files=[a.model,a.client,a.firmware,a.head_module,a.head_lib,*modules.values(),*paths.values(),*libs]
        hashes={str(f.absolute()):digest(f) for f in files if f.is_file()}
        require(all(f.is_file() for f in files) and all(pins.get(k)==v for k,v in hashes.items())
                and hashes[str(a.model.absolute())]==MODEL_SHA,"input digest mismatch or pin missing")
        require(hashes[str((a.runtime/"libggml-cpu.so").absolute())]==BACKEND_SHA and
                all(hashes[str(path.absolute())]==PROVIDER_SHA[key] for key,path in paths.items()), "wrong PRG1 audit ABI")
        require(hashes[str((a.runtime/"libllama.so").absolute())]=="54b95d6b179e49514b2ae09bdc4de1ebd07468d975c7a1330b5fa9e67e710d99" and
                hashes[str(a.head_lib.absolute())]=="76536fe6700bbae8c75e7a017529a48264a71de90ee99af37cd7699630dfabca",
                "wrong KHH2 library")
        if "fifth" in modules:
            require(hashes[str(modules["fifth"].absolute())]=="b4267e91dc01ba8a97b47a8fcbe0db395ff623c4a604114ea68eb75618935a22",
                    "old single-aperture driver or unreviewed fifth module")
        binding={key:body_binding(key) for key in modules}
        cases=read_oracles(a.search,a.heldout)
        write_json(a.out/"inputs.json",dict(files=hashes,body_binding=binding,pins=digest(a.pins),runner=digest(__file__),
                                            oracles={key:val[1] for key,val in PROMPTS.items()}))
        for name,arm,rnd,transport in schedule(a.mode,candidates):
            label=f"{rnd}-{name}-{arm}-{transport}"
            system_check(a.firmware)
            progress["attempting"]=label
            write_json(status,progress)
            env={k:v for k,v in os.environ.items() if not k.startswith(("FC_","PFL_","KHH_","KHC_","KV260_","GEMMA_","LD_","GGML_","LLAMA_","OMP_"))}
            env.update(GEMMA_SAMPLER="neon",GEMMA_POOL="pinned",GEMMA_POLL="0",GEMMA_BATCH_THREADS="3",
                       GEMMA_FLASH="auto",GEMMA_UBATCH="128",LD_LIBRARY_PATH=str(a.runtime),
                       LD_PRELOAD=f"{paths[transport]}:{a.head_lib}" if transport in paths else str(a.head_lib),PFL_ENABLE="0",KHH_ENABLE=str(int(arm!="cpu")),
                       KHH_VERIFY=str(int(arm=="checked")),FC_VERIFY=str(int(arm=="checked")),
                       FC_PROJECTION=("body4" if transport=="body4" else "prg") if arm in ("prg","checked") else "native")
            if transport=="hybrid":
                env.update(FC_SCALAR_DSO=str(paths["fifth"].absolute()),FC_FOUR_DSO=str(paths["body4"].absolute()))
            invocation=[str(a.client),str(a.model),"3",cases[name]["request"]["prompt"],"16"]
            selected={k:env[k] for k in env if k.startswith(("GEMMA_","PFL_","KHH_","FC_","LD_"))}
            write_json(a.out/(label+".invocation.json"), dict(argv=invocation,settings=selected,
                       firmware=a.firmware.name,transport=transport,deadline_s=ARM_CAP))
            err=a.out/(label+".stderr")
            stdout=a.out/(label+".json")
            remaining=deadline-time.monotonic()
            require(remaining>0,"global deadline exhausted")
            with stdout.open("x") as out,err.open("x") as log:
                subprocess.run(invocation,
                               env=env,stdout=out,stderr=log,check=True,timeout=min(ARM_CAP,remaining))
            system_check(a.firmware)
            metrics=validate(err.read_text(),json.loads(stdout.read_text()),cases[name],name,arm,transport)
            progress["completed"].append(dict(label=label,arm=arm,transport=transport,prompt=name,round=rnd,metrics=metrics,
                                              stderr_sha=digest(err),stdout_sha=digest(stdout)))
            write_json(status,progress)
        if a.mode=="full":
            runs={(r["round"],r["prompt"],r["transport"]):r["metrics"] for r in progress["completed"]}
            pairs={arm:{n:[runs[r,n,arm]["app_tps"]/runs[r,n,"head"]["app_tps"] for r in range(1,4)]
                        for n in PROMPTS} for arm in candidates}
            progress["app_ratio_vs_matched_head"]=pairs
            progress["median_ratio"]={arm:{n:statistics.median(v) for n,v in pair.items()}
                                      for arm,pair in pairs.items()}
        require(time.monotonic()<=deadline,"global acquisition deadline")
        progress.update(state="short_qualification_only" if a.mode=="smoke" else "cohort_measured",
                        verified_scope="token IDs, delivered bytes, sampled projection arithmetic, certified head",
                        promotion="pending independent comparison to champion and full-product gates")
        del progress["attempting"]
    except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        progress["reason"]=str(exc)
        raise
    finally:
        write_json(status,progress)

if __name__=="__main__":
    main()
