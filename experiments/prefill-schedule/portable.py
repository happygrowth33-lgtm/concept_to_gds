"""Replay public schedule and compare every DAG and lifetime row, without native inputs."""
import gzip
import json
import tempfile
from pathlib import Path
from check import EPOCH, Session, compact_tables, compare, ffn_dag, digest, require

here=Path(__file__).resolve().parent
ev=here/'evidence'
for line in (ev/'SHA256SUMS').read_text().splitlines():
    sha,name=line.split('  ',1)
    require(digest((here/name).read_bytes())==sha,'public file binding '+name)
deck=json.loads(gzip.decompress((ev/'deck.json.gz').read_bytes()))
receipt=json.loads((ev/'receipt.json').read_text())
a=Session(EPOCH,0);b=Session(EPOCH,0)
tokens=dict(enumerate([2,818,5279,529,7001,563,9079]))
with tempfile.TemporaryDirectory() as tmp:
    out=Path(tmp)
    for case in receipt['groups']:
        positions=case['positions']
        _,pair=compare(a,b,deck,positions,tokens,{5,6},len(positions)==2,inventory=positions==[4,5])
        require(digest(repr(sorted(pair['values'].items())).encode())==case['provenance_sha256'],'symbolic versions')
        if positions==[4,5]:
            require(compact_tables(pair,out)==receipt['peak_live_value_bytes_conservative'],'peak liveness')
            ffn_dag(deck,pair,out)
            for x in out.iterdir():require(x.read_bytes()==(ev/x.name).read_bytes(),'DAG or lifetime mismatch '+x.name)
for pos in (510,511,512):
    _,pair=compare(Session(EPOCH,pos),Session(EPOCH,pos),deck,[pos,pos+1],{pos:2,pos+1:818},set(),True)
    require(pair['kv_rows_read']==receipt['boundary_rows_read_all_layers'][str(pos)],'boundary replay')
print('PASS public digests, all 18 layer pair schedules, complete DAG and lifetimes, three ring boundaries')
