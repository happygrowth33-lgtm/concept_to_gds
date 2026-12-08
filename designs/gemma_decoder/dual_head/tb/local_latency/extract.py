"""Build exact ordered demands and synthetic data for a bounded released local trace."""
import csv
import gzip
import hashlib
import io
from pathlib import Path
import sys

trace_path,out=map(Path,sys.argv[1:])
data=trace_path.read_bytes()
if trace_path.suffix==".gz":
    data=gzip.decompress(data)
if hashlib.sha256(data).hexdigest()!="5fc911d9e73f6a3dcc0bf9cc004d3b9fd2016d039f7ac5750bedc5cdd1cfe895":
    raise ValueError("wrong img03 local trace")
rows=list(csv.DictReader(io.StringIO(data.decode())))
first={}
for row in rows:
    first.setdefault(int(row["op"]),int(row["pc"]))
assert set(first)=={2,3,4,5,8,9,10,11,12}
selected=[r for r in rows if int(r["pc"]) in first.values()]
mem={}
def initial(address):
    return hashlib.sha256(f"r41-memory-{address}".encode()).digest()[:16].hex()
def word(address):
    return mem.get(address) or initial(address)
with (out/"demands.txt").open("x") as demands,(out/"read.hex").open("x") as beats:
    seq=0
    i=0
    while i<len(selected):
        r=selected[i];i+=1
        if r["event"]=="T":
            continue
        pc,op,addr=map(int,(r["pc"],r["op"],r["address"]))
        kind=r["event"]
        assert kind in ("r","w") and int(r["beats"])==1
        if kind=="w":
            mem[addr]=hashlib.sha256(f"r41-write-{seq}-{addr}".encode()).digest()[:16].hex()
        want=word(addr)
        length=physical=0
        if i<len(selected) and selected[i]["event"]==kind.upper():
            event=selected[i];i+=1
            assert int(event["pc"])==pc
            length,physical=map(int,(event["beats"],event["address"]))
            if kind=="r":
                assert length==16 and physical==(addr&~255)
                for n in range(length):
                    beats.write(word(physical+16*n)+"\n")
            else:
                assert length==1 and physical==addr
        assert kind=="r" or length==1
        demands.write(f"{pc} {op} {int(kind=='w')} {addr:08x} {length} {physical:08x} {want}\n")
        seq+=1
assert seq==3158
