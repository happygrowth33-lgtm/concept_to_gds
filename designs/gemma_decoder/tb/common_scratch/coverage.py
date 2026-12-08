"""Reconcile ROM, accepted traffic, and directly captured local addresses. No data values."""
import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("campaign", type=Path)
args = parser.parse_args()
root = args.campaign
trace = root/"full16-lines1-24-12-run"
fixture = root/"full16-run/fixture"
deckpath = root/"physical/resident-ffn4-rope-m4-img03-stage/deck.json"
pins = {
    trace/"full.csv":"f81a043915ea7710825f0713e4d53942e5ef1e9e78c12d20080a7148d877040e",
    trace/"axi.csv":"22841f38cf1230dc3ab37050a46414bac7ca946590fdbf5f68c33cd7914dfe3e",
    trace/"logical.csv":"ebf43053f03405a5f6c8790840ac3beb1d0ee21502a1dbd3ffe6a33f6b94b8dd",
    trace/"decode-local.csv":"5fc911d9e73f6a3dcc0bf9cc004d3b9fd2016d039f7ac5750bedc5cdd1cfe895",
    fixture/"expected.tsv":"7859d19ddc67197193763bc7a90b23bc5dcb1486a899384b4483c0d333c5e978",
    deckpath:"ee8505a7c1101c64a64fa0fd006c3b6c666645c4a9d732cbea044e999e940b43",
}
for path, expected in pins.items():
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, path.name
deck = json.loads(deckpath.read_text())
arenas = {}
for line in (fixture/"arenas.tsv").read_text().splitlines():
    name,base,size,_ = line.split("\t")
    arenas[name] = int(base),int(size)
assert list(arenas) == ["proj","coeff","head","scratch","cache","rope","reserved"]
assert [size for base,size in arenas.values()] == deck["arena_bytes"]
assert [base for base,size in arenas.values()] == [0x01000000,0x09000000,0x10000000,0x20000000,0x30000000,0x38000000,0x40000000]
base,size = arenas["scratch"]


def region(a, size):
    matches = [k for k,(start,n) in arenas.items() if start<=a and a+size<=start+n]
    assert len(matches)==1
    return matches[0]


def operand(stored):
    if not stored:
        return 0
    return list(arenas.values())[(stored>>28)-1][0]+(stored&0xfffffff)


def rows(path):
    with path.open() as f:
        yield from csv.DictReader(f)


def keyed(path, keys):
    out = {}
    for row in rows(path):
        v = {k:int(val) for k,val in row.items()}
        key = tuple(v[k] for k in keys)
        assert key not in out
        out[key] = v
    return out


ax = keyed(trace/"axi.csv", ["position","pc","hp"])
log = keyed(trace/"logical.csv", ["position","pc"])
expected_rows = [list(map(int,l.split())) for l in (fixture/"expected.tsv").read_text().splitlines()]
desc = {(v[0],v[1]): v for v in expected_rows}
events = defaultdict(list)
direct = defaultdict(Counter)
pc_reads = defaultdict(Counter)
for r in rows(trace/"decode-local.csv"):
    pc,op,e,a,n = int(r["pc"]),int(r["op"]),r["event"],int(r["address"]),int(r["beats"])
    if e == "T":
        continue
    k = region(a,16*n)
    direct[e][k] += 16*n
    assert op == deck["ops"][pc]["words"][0]
    if e == "R":
        pc_reads[pc][k] += 16*n
    if e in ("r","w") and k == "scratch":
        assert a+16*n <= base+65536
        events[pc].append((e,a))

# Columns are byte-enabled writes, accepted 16-byte read payload and accepted bursts/responses.
per_position = defaultdict(Counter)
by_op = defaultdict(Counter)
by_arena = defaultdict(Counter)
by_phase = defaultdict(Counter)
ownership = defaultdict(Counter)
p6_slots = defaultdict(Counter)
last_writer = {}
uninitialized = []


def add(p,op,arena,owner,metric,n):
    for counts in (per_position[p],by_op[op],by_arena[arena],by_phase["prefill" if p<6 else "decode"]):
        counts[f"{owner}_{arena}_{metric}"] += n


def raw(pc,owner,e,a):
    slot = f"0x{(a-base)//4096*4096:05x}"
    p6_slots[slot][owner+"_"+e+"_demand_bytes"] += 16
    if e == "w":
        last_writer[a] = (pc,owner)
    elif a not in last_writer:
        uninitialized.append((pc,slot))
    else:
        prod,src = last_writer[a]
        assert prod < pc
        ownership[f"{src}_to_{owner}"]["consumer_bytes"] += 16
        ownership[f"{src}_to_{owner}"]["consumer_beats"] += 1


head_ops = (14,16,17)
seen = set()
for row in csv.reader((trace/"full.csv").open()):
    if row[0] != "retire":
        continue
    p,pc,op,cmdrb,cmdwb,actualrb,actualwb,ar,aw,cycles=map(int,row[1:])
    key=p,pc
    assert key not in seen
    seen.add(key)
    v=desc[key]
    words=deck["ops"][pc]["words"]
    assert op == v[2] == words[0] and v[5:7]==words[2:4]
    src=[operand(x) for x in words[4:8]]
    if op==8:
        src[1]+=(p+2048*((words[1]>>16)&1))*1024
    assert src==v[7:11], (key,src,v[7:11])
    lanes=[ax[p,pc,i] for i in range(4)]
    rd=sum(x["r"]*16 for x in lanes)
    wb=sum(x["wbytes"] for x in lanes)
    assert rd==actualrb and wb==actualwb==cmdwb
    assert ar==sum(x["ar"] for x in lanes) and aw==sum(x["aw"] for x in lanes)
    assert all(x["aw"]==x["b"] for x in lanes)
    if op==1:
        assert not (rd or wb or ar or aw)
        continue
    assert wb and aw and lanes[0]["wbytes"]==wb and sum(x["w"] for x in lanes[1:])==0
    write_addr=src[2] if op==10 else src[3]
    wa=region(write_addr,wb)
    if wa=="scratch":
        if op==14:
            assert write_addr==base+0x15000 and wb==4
            wa="token"
        else:
            assert write_addr+wb<=base+65536
    else:
        assert wa=="cache" and op==10
    owner="head" if op in head_ops else "local"
    add(p,op,wa,owner,"write_bytes",wb)
    add(p,op,wa,owner,"W",lanes[0]["w"])
    add(p,op,wa,owner,"B",aw)
    if op in head_ops:
        assert region(src[0],16)=="scratch" and src[0]==base+0x3000
        # Weight readers issue identical shard bursts on the four lanes. HP0 starts with activation.
        act_r=lanes[0]["r"]-lanes[1]["r"]
        act_ar=lanes[0]["ar"]-lanes[1]["ar"]
        assert all(lanes[i]["r"]==lanes[1]["r"] and lanes[i]["ar"]==lanes[1]["ar"] for i in (2,3))
        assert act_r=={640:43,1024:68,2048:136}[v[5]]
        assert act_ar==(act_r+15)//16
        weights=region(src[1],16)
        for area,bytes_read,bursts in [("scratch",act_r*16,act_ar),(weights,rd-act_r*16,ar-act_ar)]:
            add(p,op,area,owner,"read_bytes",bytes_read)
            add(p,op,area,owner,"AR",bursts)
        if p==6:
            for a in range(src[0],src[0]+act_r*16,16):
                raw(pc,owner,"r",a)
            if wa=="scratch":
                for a in range(write_addr,write_addr+wb,16):
                    raw(pc,owner,"w",a)
        continue
    logical=log[key]
    assert not any(x["r"] or x["ar"] or x["aw"] for x in lanes[1:])
    assert logical["demand_write_beats"]==lanes[0]["w"]==aw and wb==16*aw
    assert logical["physical_read_beats"]*16==rd==256*ar
    if op==2:
        split={"head":rd}
    elif op in (3,5,9,10,12):
        split={"scratch":rd}
    elif op in (4,8):
        # Same flushed, fully associative line cache and same relative addresses.
        # Op8's only variable address is a whole-line translation (+1024 per position).
        split=dict(pc_reads[pc])
        assert set(split)=={"scratch","coeff" if op==4 else "rope"}
    elif op==11:
        # Exactly 256 contiguous query beats before all KV reads. No query revisit.
        assert src[0]%256==0 and logical["demand_read_beats"]==256+64*(p+1)
        split={"scratch":4096,"cache":rd-4096}
    else:
        raise ValueError(op)
    assert rd==sum(split.values()) and all(n%256==0 for n in split.values())
    if p==6:
        assert split==dict(pc_reads[pc])
        for e,a in events[pc]:
            raw(pc,owner,e,a)
    for area,n in split.items():
        add(p,op,area,owner,"read_bytes",n)
        add(p,op,area,owner,"AR",n//256)
assert len(per_position)==21 and not uninitialized
assert seen == {(p,pc) for p,pc,h in ax}
total = sum(per_position.values(), Counter())
out = dict(trace_sha256={path.name:h for path,h in pins.items()}, direct_p6_local_bytes=direct,
           inferred_and_measured_request=total, phase=by_phase, by_opcode=by_op,
           by_position=per_position, p6_scratch_RAW=ownership, p6_slots=p6_slots)
print(json.dumps(out,sort_keys=True,indent=2))
