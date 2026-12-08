"""Independently reconcile each sorted mutable-write receipt against accepted HP W beats."""
import csv
from itertools import groupby
import json
from pathlib import Path
import struct
import sys

from prepare import check,sha


def audit(folder):
    header=struct.Struct("<III")
    record=struct.Struct("<II16s")
    commands=beats=strobed_bytes=0
    with (folder/"writes.bin").open("rb") as data,(folder/"axi.csv").open() as f:
        def key(row):return (int(row["position"]),int(row["pc"]))
        for (pos,pc),rows in groupby(csv.DictReader(f),key=key):
            lanes=list(rows)
            check(len(lanes)==4,"missing HP ledger")
            p,i,count=header.unpack(data.read(header.size))
            check((p,i)==(pos,pc) and count==sum(int(r["w"]) for r in lanes),"write header/HP beat count mismatch")
            total=0
            previous=-1
            for _ in range(count):
                addr,strobe,bits=record.unpack(data.read(record.size))
                check(addr>=previous and addr%16==0 and strobe<=0xffff,"write address or strobe malformed")
                previous=addr
                check(all(b==0 for j,b in enumerate(bits) if not strobe&(1<<j)),"unmasked byte in write receipt")
                total+=strobe.bit_count()
            check(total==sum(int(r["wbytes"]) for r in lanes),"strobed byte count mismatch")
            commands+=1;beats+=count;strobed_bytes+=total
        check(not data.read(1),"trailing writes without a descriptor")
    check(commands>0 and beats>0 and strobed_bytes>0,"empty write transcript")
    return dict(commands=commands,write_beats=beats,strobed_bytes=strobed_bytes,sha256=sha(folder/"writes.bin"))


if __name__=="__main__":print(json.dumps(audit(Path(sys.argv[1])),indent=2))
