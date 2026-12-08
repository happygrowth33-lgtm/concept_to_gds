"""Bounded R2-only candidate replay; the existing scalar baseline is read-only."""
import argparse
import csv
import hashlib
import json
import os
import signal
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def check(ok,why):
    if not ok:
        raise ValueError(why)


def put(p,obj):
    with p.open("x") as f:
        json.dump(obj,f,indent=2,sort_keys=True)
        f.write("\n")


def replace(s,a,b):
    check(s.count(a)==1,"missing or ambiguous instrumentation anchor")
    return s.replace(a,b)


def fixture_inputs(root):
    fixture=root/"build/kv260-gemma-dma-evolve/full16-run/fixture"
    meta=json.loads((fixture/"fixture.json").read_bytes())
    for name,digest in meta["fixture_files_sha256"].items():
        check(sha(fixture/name)==digest,"unbound fixture "+name)
    for arena in meta["arenas"]:
        if arena["path"]:
            check(sha(Path(arena["path"]))==arena["sha256"],"unbound arena "+arena["name"])
    return fixture


def prepare(root,out,vector):
    d=root/"build/kv260-gemma-dma-evolve"
    r=d/"tier1-whole-request-run03/scalar"
    pins=json.loads((Path(__file__).with_name("pins.json")).read_text())
    files={k:root/k for k in pins["files"]}
    for k,f in files.items():
        check(sha(f)==pins["files"][k],"input drift "+k)
    check(sha(vector)==pins["vector"],"unfrozen repair")
    out.mkdir()
    stage=out/"stage"
    with tarfile.open(r/"source.tar") as tar:
        for member in tar:
            check(member.isfile() and not Path(member.name).is_absolute() and ".." not in Path(member.name).parts,"archive member")
            dest=stage/member.name
            dest.parent.mkdir(exist_ok=True,parents=True)
            with dest.open("xb") as stream:
                stream.write(tar.extractfile(member).read())
    target=stage/"rtl/011_gemma_vector_ops.sv"
    for row in (stage/"SHA256SUMS").read_text().splitlines():
        h,f=row.split()
        check(sha(stage/f)==h,"unverified base "+f)
    before=sha(target)
    shutil.copyfile(vector,target)
    changed=[f for row in (stage/"SHA256SUMS").read_text().splitlines() for h,f in [row.split()] if sha(stage/f)!=h]
    check(changed==["rtl/011_gemma_vector_ops.sv"],"expected exactly one changed member")
    shutil.copyfile(r/"observed_decoder.sv",out/"observed_decoder.sv")
    sparse=d/"l2-throughput-run/run03/scalar/axi_memory.hpp"
    shutil.copyfile(sparse,out/"axi_memory.hpp")
    text=(r/"ffn_system.cpp").read_text()
    text=replace(text,"#include \"axi_memory.hpp\"",'#include "axi_memory.hpp"\nstruct LayerComplete {};')
    text=replace(text,"std::all_of(region.born.begin()+offset,region.born.begin()+offset+4,\n                    [](uint8_t written){return written!=0;})","region.valid_byte(offset) && region.valid_byte(offset+1) && region.valid_byte(offset+2) && region.valid_byte(offset+3)")
    text=replace(text,"region.ram[offset+i]","region.at(offset+i)")
    text=replace(text,"        active.reset();",'''        if(p==0 && idx==32) {
            require(retired==33 && ffn_commands==1 && op==12, "wrong bounded endpoint");
            std::cout<<"FMA_LAYER_END,"<<retired<<","<<cycle<<std::endl;
            throw LayerComplete{};
        }
        active.reset();''')
    text=replace(text,"    app.run();","    try { app.run(); } catch(const LayerComplete&) {}")
    source=out/"ffn_system.cpp"
    source.write_text(text)
    sv=sorted(f for f in (stage/"rtl").iterdir() if f.name!="gemma_resident_top.v")
    cmd=["nice","-n","18","verilator","--cc","--exe","--build","-j","1","-O2","-Wno-fatal","--top-module","observed_decoder",
         "-CFLAGS","-std=c++17 -O1 -DDUAL_SIM=0","--Mdir",str(out/"obj"),"-I"+str(stage/"include"),
         "-DGQA_FOLDED_EXP","-DGQA_OUTPUT_LOOKAHEAD",*map(str,sv),str(out/"observed_decoder.sv"),str(source)]
    put(out/"stage.json",dict(base=sha(r/"source.tar"),old_vector=before,vector=sha(target),changed=changed,deck=sha(stage/"memory/deck.hex"),
                             harness=sha(source),memory=sha(sparse),top=sha(out/"observed_decoder.sv"),argv=cmd))
    return cmd


def ledger(path):
    result={}
    with path.open() as f:
        for kind,*row in csv.reader(f):
            if kind=="retire":
                p,pc,*v=map(int,row)
                if p>0 or pc>32:
                    break
                check(pc==len(result),"missing descriptor")
                result[pc]=v
    check(len(result)==33,"incomplete layer")
    return result


def verify(root,out,reference=False):
    d=root/"build/kv260-gemma-dma-evolve"
    native=root/"build/n4h1-full-request/designs/gemma_decoder/n4h1_full_request"
    sys.path.insert(0,str(native))
    from layer import expected
    from score import chunks,BEAT
    base=d/"l2-throughput-run/run03/scalar/O2"
    case=base if reference else out/"run"
    pins=json.loads(Path(__file__).with_name("pins.json").read_text())
    for k,h in pins["files"].items():
        check(sha(root/k)==h,"input drift "+k)
    rows,want=expected(root,root/"build/n4h1-full-request/build/r2")
    sql=list(chunks(base/"writes.bin"))[:33]
    records=list(chunks(case/"writes.bin"))
    if reference:
        records=records[:33]
    check(records==sql and [(p,i) for p,i,b in sql]==[(0,i) for i in range(33)] and not sql[0][2],"scalar write mismatch")
    coverage={}
    for p,i,raw in records[1:]:
        addr=rows[i][9 if i==22 else 10]
        target=want[i]
        beats=list(BEAT.iter_unpack(raw))
        check([(a,s) for a,s,_ in beats]==[(addr+j,65535) for j in range(0,len(target),16)] and
              b"".join(data for a,s,data in beats)==target,f"native mismatch at PC{i}")
        coverage[i]=len(target)
    check(sum(coverage.values())==53664,"native size")
    a,b,c=ledger(case/"full.csv"),ledger(base/"full.csv"),ledger(d/"full16-lines1-24-12-run/full.csv")
    for pc in b:
        check(a[pc][:-1]==b[pc][:-1] and b[pc][:-1]==c[pc][:-1],f"op/traffic at PC {pc}")
    def read_buses(folder):
        with (folder/"axi.csv").open() as f:
            return {(int(r["pc"]),int(r["hp"])):tuple(int(r[k]) for k in ("ar","r","aw","w","b","wbytes"))
                    for r in csv.DictReader(f) if r["position"]=="0" and int(r["pc"])<=32}
    check(read_buses(base)==read_buses(case) and len(read_buses(case))==132,"four-port handshake disagreement")
    def read_demand(folder):
        with (folder/"logical.csv").open() as f:
            return [r for r in csv.DictReader(f) if r["position"]=="0" and int(r["pc"])<=32]
    check(read_demand(base)==read_demand(case) and len(read_demand(case))==len([pc for pc in a if a[pc][0] not in (14,16,17)]),"local access disagreement")
    for name in ("ffn-in.bin","ffn-out.bin"):
        check((case/name).read_bytes()==(base/name).read_bytes(),"FFN payload "+name)
    ops={pc:dict(candidate=a[pc][-1],scalar=b[pc][-1],old_24_12=c[pc][-1]) for pc in a if a[pc][0]==8}
    check(list(ops)==[9,12,15,18,21],"op8 scope")
    clocks={k:sum(v[-1] for v in l.values()) for k,l in (("candidate",a),("scalar",b),("old_24_12",c))}
    endbase=int(next(x for x in (base/"full.csv").read_text().splitlines() if x.startswith("L2TIME,body,")).split(",")[2])
    endpoint=endbase
    if not reference:
        check((case/"full.code").read_text().strip()=="0","missing clean exit")
        tail=(case/"full.csv").read_text().splitlines()[-1].split(",")
        check(tail[:2]==["FMA_LAYER_END","33"],"not at PC32")
        endpoint=int(tail[2])
    per_pc={pc:dict(op=a[pc][0],scalar_clocks=b[pc][-1],observed_clocks=a[pc][-1],
                    delta_clocks=a[pc][-1]-b[pc][-1]) for pc in a}
    return dict(pc_intervals=per_pc,independent_native_bytes=sum(coverage.values()),retirements=33,op8_issue_to_retire=ops,all_issue_to_retire=clocks,
                candidate_endpoint_clock=endpoint,scalar_endpoint_clock=endbase,bytes_per_descriptor=coverage,
                matched_bus_rows=132,ffn_in_sha=sha(case/"ffn-in.bin"),ffn_out_sha=sha(case/"ffn-out.bin"),
                credited_scope="first token layer zero through PC32, rotary position zero, no generated tokens")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["build","run","baseline","score"])
    p.add_argument("root",type=Path);p.add_argument("out",type=Path);p.add_argument("vector",type=Path,nargs="?")
    arg=p.parse_args();root=arg.root.resolve();out=arg.out.resolve()
    if arg.action=="build":
        cmd=prepare(root,out,arg.vector)
        with (out/"compile.log").open("xb") as log:
            subprocess.run(cmd,cwd=out/"stage/memory",stdout=log,stderr=subprocess.STDOUT,check=True)
        put(out/"binary.json",dict(sha256=sha(out/"obj/Vobserved_decoder"),stage=sha(out/"stage.json")))
    elif arg.action=="run":
        binary=out/"obj/Vobserved_decoder"
        check(sha(binary)==json.loads((out/"binary.json").read_text())["sha256"],"binary drift")
        named=out/"r2_fma_pc32_only"
        named.hardlink_to(binary)
        stage=json.loads((out/"stage.json").read_text())
        config=json.loads((Path(__file__).with_name("pins.json")).read_bytes())
        check(stage["vector"]==config["vector"]==sha(out/"stage/rtl/011_gemma_vector_ops.sv") and
              sha(out/"stage/memory/deck.hex")==stage["deck"],"stage changed after compile")
        case=out/"run"
        case.mkdir()
        fixture=fixture_inputs(root)
        cmd=["nice","-n","18","/usr/bin/time","-l",str(named),str(fixture),"normal","400000","striped",str(case),"192","96"]
        put(case/"argv.json",dict(argv=cmd,binary=sha(named),fixture=sha(fixture/"fixture.json")))
        with (case/"full.csv").open("xb") as f,(case/"time.log").open("xb") as e:
            proc=subprocess.Popen(cmd,stdout=f,stderr=e,cwd=out/"stage/memory",start_new_session=True)
            try:
                rc=proc.wait(timeout=32)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGTERM)
                rc=proc.wait()
        (case/"full.code").write_text(str(rc)+"\n")
        check(rc==0,"candidate exited "+str(rc))
        put(out/"result.json",verify(root,out))
    elif arg.action=="baseline":
        print(json.dumps(verify(root,out,True),indent=2))
    else:
        print(json.dumps(verify(root,out),indent=2))
