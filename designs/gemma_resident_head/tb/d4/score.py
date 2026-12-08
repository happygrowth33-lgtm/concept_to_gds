"""Score full positive and negative op17 logs, compare independent byte XORs and board table."""
import argparse
import array
import csv
import functools
import hashlib
import json
import operator
from pathlib import Path
import struct
import sys

p = argparse.ArgumentParser(description=__doc__)
for n in ("results", "fixture", "projections", "stage", "board_gelu"):
    p.add_argument(n,type=Path)
args = p.parse_args()
def require(condition, message):
    if not condition:
        raise ValueError(message)
def sha(data):
    return hashlib.sha256(data).hexdigest()
def xor(data):
    words=array.array("I")
    words.frombytes(data)
    if sys.byteorder!="little":
        words.byteswap()
    return functools.reduce(operator.xor,words,0)
def hex_file(path):
    return [int(w,16) for w in path.read_text().split()]

raw=args.board_gelu.read_bytes()
require(sha(raw)=="b3975a17289009855950c7c44d48f1ac60111f2db173b8d575e4fdc93adec828","board table")
groups=hex_file(args.stage/"memory/gelu_groups.hex")
shapes=hex_file(args.stage/"memory/gelu_shapes.hex")
reachable=0
for addr, (word,) in enumerate(struct.iter_unpack("<H",raw)):
    mag=addr&0x7fff
    if mag>0x4900:
        continue
    g=groups[(mag>>3)+2337*(addr>>15)]
    delta=shapes[g>>16]>>(9*(addr&7))&511
    require((((g&65535)+(delta if delta<256 else delta-512))&65535)==word, "compact table mismatch")
    reachable+=1
require(reachable==37378,"board table coverage")

manifest=json.loads((args.fixture/"fixtures.json").read_text())
cases={}
for line in (args.fixture/"cases.tsv").read_text().splitlines():
    name,op,layer,width,rows,gate,down=line.split()
    if op=="17":
        cases[name]=(int(layer),int(gate),int(down))
require(len(cases)==121,"fixture count")
arena=args.projections.read_bytes()
require(sha(arena)==manifest["projection_arena_sha256"],"arena")
@functools.cache
def layer_xor(gate,down):
    shard=348160
    return [functools.reduce(operator.xor,
                [xor(arena[base+i*shard:base+(i+1)*shard]) for base in (gate,gate+4*shard,down)],0)
            for i in range(4)]
expected={}
for name,(_,gate,down) in cases.items():
    exp=layer_xor(gate,down).copy()
    exp[0]^=xor((args.fixture/name/"act.bin").read_bytes())
    expected[name]=exp+[xor((args.fixture/name/"down.bin").read_bytes())]
report={"scope":"single-clock scalar img03 gemma_resident_head op17 RTL simulation",
        "compact_board_table_values":reachable, "board_table_sha256":sha(raw),
        "fixture_inputs":{k:v for k,v in manifest.items() if k!="weights"},
        "variants":{}}
for variant in ("img03","legal2","d4c","d4d","both"):
    report["variants"][variant]={}
    require((args.results/(variant+".rc")).read_text().strip()=="0",variant+" exit")
    for mode in ("lat24","hostile24"):
        path=args.results/variant/(mode+".csv")
        with path.open() as f:
            rows=list(csv.DictReader(f))
        good=[r for r in rows if r["fault"]=="good"]
        require(len(good)==121 and {r["case"] for r in good}==cases.keys(), "incomplete "+str(path))
        errors=[r for r in rows if r["fault"]!="good"]
        require(len(errors)==7 and {r["fault"] for r in errors}=={"descriptor","activation","gate","up","down","write","scale"},"fault coverage")
        for r in errors:
            typ=r["fault"]
            require(int(r["r_errors"])==(typ in ("activation","gate","up","down")) and
                    int(r["b_errors"])==(typ=="write"), "injected response")
        for r in good:
            name=r["case"]
            require(r["mode"]==mode and int(r["read_bytes"])==4178608 and int(r["write_bytes"])==2560, "total traffic")
            require(int(r["ar_bursts"])==int(r["first_r"])==int(r["rlast"])==16323 and
                    int(r["aw_bursts"])==int(r["b_responses"])==10,"transactions")
            require(int(r["min_first_r"])>=24 and int(r["min_b"])>=12,"response latency")
            require([int(r[k]) for k in ("read_xor0","read_xor1","read_xor2","read_xor3","write_xor")]
                    ==expected[name], "payload XOR "+name)
            require(int(r["position"])==(6 if "decode" in name else 5 if cases[name][0]==17 else int(name[-1])),"position")
        cycles=[int(r["cycles"]) for r in good]
        report["variants"][variant][mode]={"passed":len(good),"fault_controls":len(errors),"cycles_min":min(cycles),
                "cycles_max":max(cycles),"cycles_total":sum(cycles),"csv_sha256":sha(path.read_bytes()),
                "first_r_latency_min_max":[min(int(r["min_first_r"]) for r in good),max(int(r["max_first_r"]) for r in good)],
                "b_latency_min_max":[min(int(r["min_b"]) for r in good),max(int(r["max_b"]) for r in good)]}
print(json.dumps(report,indent=2))
