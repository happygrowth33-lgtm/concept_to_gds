"""Close inputs, semantic events and timing against independently pinned request witnesses."""
import csv
from collections import Counter
from itertools import zip_longest
from pathlib import Path
from prepare import D, PINS, RUN, check, read, sha
from audit_writes import audit

SOURCE={"short":("full16-lines1-24-12-run","full16-run/fixture","e46ca444a7852c3368ad03796fb99bb9de3c18b653ae6b9f178e780b38ecda37"),
        "storage":("storage16-lines1-24-12-run","storage16-lines1-24-12-run/fixture","bb39eb53427579a24f7030ed63128837473ed2a62d1051371a4d5b988ff0f77e")}


def inputs(shape):
    gold,fixture,pin=SOURCE[shape]
    gold,fixture=D/gold,D/fixture
    check(sha(gold/"result.json")==pin,"changed scalar reference")
    result=read(gold/"result.json")
    check(result["complete"] and sha(fixture/"fixture.json")==result["source_binding"]["fixture_sha256"],"bad reference binding")
    meta=read(fixture/"fixture.json")
    for name,digest in meta["fixture_files_sha256"].items():
        check(sha(fixture/name)==digest,"changed fixture "+name)
    for record in meta["arenas"]:
        if record["path"]:check(sha(Path(record["path"]))==record["sha256"],"changed model arena")
    req=read(fixture/"request.json")
    native=D.parent/f"kv260-gemma-live-ffn/board/three213/model/1-cpu-{shape}.json"
    api=D/"full16-lines1/systems/ssd_npu/gemma_board/evidence/ollama.json"
    check(sha(native)==result["native_sha256"]==meta["native_source_sha256"],"native oracle changed")
    check(sha(api)==result["ollama_sha256"]==meta["ollama_source_sha256"],"Ollama oracle changed")
    n,o=read(native),read(api)["prompts"][shape]["response"]
    check(n["prompt_ids"]==req["prompt_ids"] and n["output_ids"]==req["expected_ids"]==result["ddr_ids"]==result["mmio_ids"]
          and o["context"]==req["prompt_ids"][1:]+req["expected_ids"],"oracle IDs disagree")
    check(n["delivered_hex"]==req["expected_prefix_hex"]==o["response"].encode().hex(),"oracle text differs")
    for name,digest in result["raw_sha256"].items():check(sha(gold/name)==digest,"changed reference "+name)
    for name,key in (("ffn-in.bin","ffn_input_sha256"),("ffn-out.bin","ffn_output_sha256")):
        check(sha(gold/name)==result[key],"changed FFN reference")
    head_rows=[list(map(int,row.split())) for row in (fixture/"expected.tsv").read_text().splitlines() if row.split()[2]=="14"]
    check(head_rows and all(r[1]==545 and r[5:7]==[640,262144] and r[11:13]==[178258608,4] for r in head_rows),
          "full vocabulary head descriptor missing")
    return gold,fixture,req


def semantic(path,positions):
    records=[]
    for row in csv.reader(path.open()):
        tag=row[0]
        if tag in ("retire","ffn","port","ddr_token","submit") and int(row[1])<positions:
            fields=list(map(int,row[1:]))
            if tag=="retire":fields.pop()
            if tag=="ffn":del fields[3]
            records.append((tag,fields))
    return records


def metric_rows(path):
    with path.open() as f:return [{k:int(v) for k,v in row.items()} for row in csv.DictReader(f)]


def score(arm,shape,count,out):
    gold,fixture,req=inputs(shape)
    meta=read(RUN/arm/"binary.json")
    check(sha(RUN/arm/"source.tar")==meta["archive_sha256"]==PINS[arm],"stage drift")
    check(sha(RUN/arm/"obj/Vobserved_decoder")==meta["binary_sha256"],"binary drift")
    check((out/"full.code").read_text()=="0\n" and (out/"full.err").stat().st_size==0,"incomplete simulation")
    ids=req["expected_ids"][:count]
    prompt=req["prompt_ids"]; n=len(prompt)+count-1
    trace=out/"full.csv"
    records=semantic(trace,n)
    check(records==semantic(gold/"full.csv",n),"descriptor/port/FFN/DDR/submit event differs from independent baseline")
    with trace.open() as file:
        full=list(csv.reader(file))
    tokens=[(int(i),int(v)) for tag,*fields in full if tag=="token" for i,v in [fields]]
    submissions=[row[1:] for kind,row in records if kind=="submit"]
    check(tokens==list(enumerate(ids)) and len(submissions)==n,"token count or order mismatch")
    check([v[0] for v in submissions]==prompt+ids[:-1],"feedback input mismatch")
    ddr=[row[-1] for kind,row in records if kind=="ddr_token"]
    check(ddr==ids,"DDR readback mismatch")
    intervals=metric_rows(out/"position-timing.csv")
    check(len(intervals)==n,"missing position intervals")
    for k,row in enumerate(intervals):
        check(row["position"]==k and row["input_id"]==(prompt+ids[:-1])[k],"MMIO input differs")
        gather=k>=len(prompt)-1
        check(row["gather"]==int(gather) and row["mmio_result"]==(ids[k-len(prompt)+1] if gather else 0),"MMIO output differs")
        check(row["start_cycle"]<row["end_cycle"] and (not k or row["start_cycle"]==intervals[k-1]["end_cycle"]),"MMIO timing discontinuity")
    nret=1+542*(len(prompt)-1)+545*count
    summary=[list(map(int,row[1:])) for row in full if row[0]=="summary"]
    check(len(summary)==1 and summary[0][0]==nret and summary[0][2]==intervals[-1]["end_cycle"],"completion receipt")
    logical=metric_rows(out/"logical.csv")
    check(logical==[r for r in metric_rows(gold/"logical.csv") if r["position"]<n],"local logical traffic differs")
    min_read=min_write=10**9
    grants=row_count=0
    with (out/"axi.csv").open() as f, (gold/"axi.csv").open() as g:
        witness=(r for r in csv.DictReader(g) if int(r["position"])<n)
        for a,b in zip_longest(csv.DictReader(f),witness):
            check(a and b,"missing per-port commands")
            for field in "position pc op hp ar r aw w b wbytes".split():check(a[field]==b[field],"different physical "+field)
            if int(a["ar"]):min_read=min(min_read,int(a["first_min"]))
            if int(a["b"]):min_write=min(min_write,int(a["b_min"]))
            grants+=int(a["r"])+int(a["w"])
            row_count+=1
    check(row_count==4*nret,"incorrect per-port command count")
    ffn=18*n
    for name,size in (("ffn-in.bin",688),("ffn-out.bin",2560)):
        blob=(out/name).read_bytes()
        check(len(blob)==ffn*size and blob==(gold/name).read_bytes()[:ffn*size],"different FFN "+name)
    hp_ns=5 if arm=="tier1" else 8
    floor_r=(192+hp_ns-1)//hp_ns; floor_b=(96+hp_ns-1)//hp_ns
    observed=(min_read,min_write)
    check(observed==(floor_r,floor_b),"latency minima differ")
    service=[list(map(int,row[1:])) for row in full if row[0]=="ddr_service"]
    check(len(service)==1 and service[0][0]==hp_ns and service[0][2]==grants,"shared service accounting")
    check(service[0][2]*16000<=service[0][1]*hp_ns*12229,"aggregate bandwidth exceeds cap")
    ops=Counter()
    for row in full:
        if row[0]=="retire":ops[int(row[3])]+=int(row[-1])
    first=intervals[len(prompt)-1]["end_cycle"]; end=intervals[-1]["end_cycle"]; start=intervals[0]["start_cycle"]
    write_check=audit(out)
    check(write_check['commands']==nret,'per-descriptor write transcript count mismatch')
    return dict(independent_write_audit=write_check,arm=arm,prompt=shape,outputs=count,positions=n,retirements=nret,ffn_commands=ffn,
                output_ids=ids,delivered_hex="".join(req["pieces_hex"][str(t)] for t in ids),
                hardware_feedback_edges=count-1,per_op_service_sys_cycles=ops,prompt_to_first_ns=(first-start)*8,
                post_first_to_final_ns=(end-first)*8,prompt_to_final_ns=(end-start)*8,
                hp_min_read_write_ns=[v*hp_ns for v in observed],hp_edges=service[0][1],shared_grants=service[0][2],
                denied_requests=service[0][3],writes_sha256=sha(out/"writes.bin"),
                watched_results=summary[0][1],stage_sha256=meta["archive_sha256"],process_rc=0,
                binary_sha256=meta["binary_sha256"],raw_sha256={f:sha(out/f) for f in ("full.csv","axi.csv","logical.csv","position-timing.csv","ffn-in.bin","ffn-out.bin")})
