"""Check paired event streams and report elapsed clocks without fitting a latency model."""
import csv
import gzip
import hashlib
import io
import json
from collections import Counter
from pathlib import Path
import sys

out,axi_path=map(Path,sys.argv[1:])
def sha(data):
    return hashlib.sha256(data).hexdigest()
def check(condition,message):
    if not condition:
        raise ValueError(message)
def histogram(values):
    return dict(sorted(Counter(values).items()))
def bounds(values):
    values = tuple(values)
    return [min(values),max(values)]
def load_rows(p):
    with p.open() as f:
        return [{k:int(v,16) if k=="addr" else int(v) for k,v in r.items()} for r in csv.DictReader(f)]
def latency(r):
    ps=r['reply_ps']-r['demand_ps']
    check(ps%8000==0,"non-system-cycle local response")
    return ps//8000

scalar=load_rows(out/"plain-0-0/events.csv")
bus=(out/"plain-0-0/bus.csv").read_bytes()
check(len(scalar)==3158,"scalar scope")
bus_counts=Counter(line.split(",")[0] for line in bus.decode().splitlines())
check(bus_counts==dict(AR=129,AW=1131,R=2064,W=1131,B=1131),"bus scope")
stages=(("demand_ps","local_req_ps"),("local_req_ps","external_req_ps"),
        ("external_req_ps","first_external_ps"),("first_external_ps","last_external_ps"),
        ("first_external_ps","first_local_ps"),("last_external_ps","last_local_ps"),
        ("first_local_ps","last_local_ps"),("last_local_ps","reply_ps"))
report={"hardware_base":"f66fbab2b4fba518ff09f78f6bae5e39cce58485","bus_payload_sha256":sha(bus),
        "bus_handshakes":bus_counts,"selected_pc_by_opcode":{r["op"]:r["pc"] for r in scalar},
        "input_demands_sha256":sha((out/"demands.txt").read_bytes()),"profiles":{}}
for profile in ("plain-0-0","plain-1-0","plain-1-1","plain-1-731","plain-1-2499","plain-1--1","nba-1-0"):
    p=out/profile
    check((p/"simulation.log").read_text().startswith("PASS 3158 demands 2064 R beats"),profile)
    check((p/"bus.csv").read_bytes()==bus,"different physical transactions or data "+profile)
    rows=load_rows(p/"events.csv")
    def key(r):
        return tuple(r[k] for k in ("seq","pc","op","kind","addr"))
    check([key(r) for r in scalar]==[key(r) for r in rows],"different demand ordering")
    classes={}
    for code,label in ((0,"line_hit"),(1,"one_beat_write"),(16,"16_beat_line_fill")):
        pairs=[(s,r) for s,r in zip(scalar,rows,strict=True) if r["kind"]==code]
        m={"count":len(pairs),"demand_to_reply_system_cycles":histogram(latency(r) for _,r in pairs),
           "increment_system_cycles":histogram(latency(r)-latency(s) for s,r in pairs)}
        if code:
            m["handshake_interval_ps"]={a+"__"+b:bounds(r[b]-r[a] for _,r in pairs) for a,b in stages}
        if code==16:
            m["external_R_valid_stalled_hp_edges"]=histogram(r["r_stall_edges"] for _,r in pairs)
            check(all(r["last_local_ps"]-r["first_local_ps"]==15*8000 for _,r in pairs),"local R bubble")
            check(all(r["last_external_ps"]-r["first_external_ps"]==
                      (15+r["r_stall_edges"])*(8000 if profile=="plain-0-0" else 5000)
                      for _,r in pairs),"unexpected external R bubble")
        classes[label]=m
    scan=next(r for r in rows if r["kind"]==16)
    report["profiles"][profile]={"first_read_sample_ps":{k:v for k,v in scan.items() if k.endswith("_ps")},
                                "events_sha256":sha((p/"events.csv").read_bytes()),"transactions":classes}
check((out/"nba-1-0/events.csv").read_bytes()==(out/"plain-1-0/events.csv").read_bytes(),"clock-process order control")
expected_rc=(out/"mutated/return-code").read_text().strip()
check(expected_rc!="0" and "local response mismatch 0" in (out/"mutated/simulation.log").read_text(),"read payload mutation")
report["read_data_negative_control"]="corrupted first demanded return word rejected at transaction 0"
axi=axi_path.read_bytes()
if axi_path.suffix==".gz":
    axi=gzip.decompress(axi)
check(sha(axi)=="22841f38cf1230dc3ab37050a46414bac7ca946590fdbf5f68c33cd7914dfe3e","short16 AXI pin")
first_data=[r for r in csv.reader(io.StringIO(bus.decode())) if r[0]=="R" and r[1]=="0"]
report["first_line_synthetic_payload_hex"]={"first":first_data[0][2],"last":first_data[-1][2]}
fills=writes=0
head0=[]
for r in csv.DictReader(io.StringIO(axi.decode())):
    if int(r["op"])==14 and int(r["hp"])==0:
        head0.append(int(r["r"]))
    if int(r["op"]) not in report["selected_pc_by_opcode"]:
        continue
    ar,b=int(r["ar"]),int(r["b"])
    check(int(r["r"])==16*ar and int(r["w"])==int(r["aw"])==b and int(r["wbytes"])==16*b,
          "full-trace local shape differs from replay")
    fills+=ar;writes+=b
check((fills,writes)==(125504,890708),"local trace count")
dual=[v["transactions"] for k,v in report["profiles"].items() if k.startswith('plain-1-')]
def extremes(key):
    values=[x for c in dual for x in c[key]["increment_system_cycles"]]
    return min(values),max(values)
f=extremes("16_beat_line_fill");w=extremes("one_beat_write")
report["short16_sensitivity"]={"observed_source_fills":fills,"observed_source_one_beat_writes":writes,
                   "original_5_to_6_ms":[(fills+writes)*n*8/1e6 for n in (5,6)],
                   "conditional_class_min_max_ms":[(fills*f[i]+writes*w[i])*8/1e6 for i in (0,1)],
                   "condition":"apply measured service changes independently to every like-shaped original transaction; full-system timing unmeasured"}
check(len(head0)==16 and set(head0)=={2785323},"unexpected vocabulary scan")
report["hp0_125_placement_wire_floor"]={"head_calls":len(head0),"hp0_read_beats_per_scan":head0[0],
                     "minimum_scan_ms_at_one_beat_per_8ns":head0[0]*8/1e6}
print(json.dumps(report,indent=2))
