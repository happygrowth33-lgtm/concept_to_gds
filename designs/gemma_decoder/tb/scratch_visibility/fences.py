"""Dirty-word coverage and burst lower bounds for the selected decoded physical ranges."""
import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

here=Path(__file__).resolve().parent
parser=argparse.ArgumentParser()
parser.add_argument("short_trace",type=Path)
args=parser.parse_args()
common=here.parent/"common_scratch"
deck=json.loads(gzip.decompress((common/"deck.json.gz").read_bytes()))["ops"]


def bursts(words):
    # At most 16 consecutive 16-byte beats, no 4KiB crossing.
    last=-2
    size=0
    count=0
    for idx in sorted(words):
        if last+1!=idx or size==16 or idx//256!=last//256:
            count+=1
            size=0
        size+=1
        last=idx
    return count


def estimate(rows):
    ledger=Counter()
    per_position=defaultdict(set)
    for row in rows:
        if row[0]!="retire":
            continue
        p,pc,op,_,_,_,wbytes,_,aw,_=map(int,row[1:])
        words=deck[pc]["words"]
        assert op==words[0]
        dst=words[7]
        if dst>>28!=4 or op==14:
            continue
        assert pc and wbytes==words[9] and wbytes%16==0
        offset=dst & 0xfffffff
        assert offset+wbytes<=65536
        dirty=set(range(offset//16,(offset+wbytes)//16))
        owner="head" if op in (16,17) else "local"
        ledger[f"{owner}_strict_AW_B"]+=aw
        ledger[f"{owner}_descriptor_dirty_write_bytes"]+=wbytes
        ledger[f"{owner}_optimistic_descriptor_flush_bursts"]+=bursts(dirty)
        ledger[f"{owner}_writer_descriptors"]+=1
        per_position[p]|=dirty
    for dirty in per_position.values():
        ledger["per_position_union_dirty_bytes"]+=16*len(dirty)
        ledger["per_position_union_optimistic_bursts"]+=bursts(dirty)
    allwords=set.union(*per_position.values())
    ledger["all_position_union_dirty_bytes"]=len(allwords)*16
    ledger["all_position_union_optimistic_bursts"]=bursts(allwords)
    ledger["positions"]=len(per_position)
    return dict(ledger)


def unpack(file,digest):
    text=gzip.decompress(file.read_bytes())
    assert hashlib.sha256(text).hexdigest()==digest
    return csv.reader(text.decode().splitlines())


short=estimate(unpack(args.short_trace/"full.csv.gz","f81a043915ea7710825f0713e4d53942e5ef1e9e78c12d20080a7148d877040e"))
held=estimate(unpack(here/"storage28-retire.csv.gz",json.loads((here/"storage28-identity.json").read_text())["full_csv_retire_subset_sha256"]))
assert short["local_strict_AW_B"]==866516 and short["head_strict_AW_B"]==16632
print(json.dumps({"selected_short21":short,"heldout_storage_position28":held},indent=2))
