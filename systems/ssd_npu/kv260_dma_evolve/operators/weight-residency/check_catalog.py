"""Check every kernel catalog entry against the geometry independently parsed from the GGUF."""
import csv
import hashlib
import json
from pathlib import Path
import re
import sys


def check(path,shards):
    pat=r'\{"([^"]+)", (\d+), (\d+), (\d+), (\d+), "([0-9a-f]{64})"\},'
    by_name={}
    for r in shards:
        by_name.setdefault(r["tensor"],[]).append(r)
    lines=path.read_text().splitlines()
    assert len(lines)==len(by_name)==126
    for slot,line in enumerate(lines):
        name,l,n,gguf,whole,sha=re.fullmatch(pat,line.strip()).groups()
        s=by_name[name]
        if slot%7==0:group_base=int(whole)
        assert all(int(r["extent_group"])==slot//7 and 4*int(r["extent_offset"])==int(whole)-group_base for r in s)
        assert sorted(int(r["port"]) for r in s)==[0,1,2,3]
        assert int(s[0]["slot"])==slot and int(s[0]["gguf_offset"])==int(gguf)
        assert int(l)==int(s[0]["q8_blocks"]) and int(n)==sum(int(r["rows"]) for r in s)
        assert all(4*int(r["arena_offset"])==int(whole) and r["tensor_sha256"]==sha for r in s)
    return {"catalog_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"slots":len(lines),
            "shard_offsets_and_source_slices":len(shards)}


if __name__=="__main__":
    print(json.dumps(check(Path(sys.argv[1]),list(csv.DictReader(Path(sys.argv[2]).open()))),indent=2))
