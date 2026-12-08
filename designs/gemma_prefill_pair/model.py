"""Compute payload geometry and ideal-overlap bounds independently of the RTL scheduler."""
from pathlib import Path
import json
import sys

WORD_BYTES=16
VECTOR_BYTES=640//32*34
ROWS_PER_GROUP=4
ROW_GROUPS=4
POSITIONS=2
WEIGHT_BASE=0x1000000+3133440
ACT_BASE=0x30000000

def burst_count(address, beats):
    count=0
    while beats:
        page_left=(4096-address%4096)//WORD_BYTES
        step=min(beats,16,page_left)
        beats-=step
        address+=step*WORD_BYTES
        count+=1
    return count

def contract(pair):
    a_beats=(VECTOR_BYTES+15)//16
    w_beats=ROWS_PER_GROUP*VECTOR_BYTES//16
    assert ROWS_PER_GROUP*VECTOR_BYTES%16==0
    activations=[(ACT_BASE+p*a_beats*16,a_beats) for p in range(POSITIONS)]
    weights=[(WEIGHT_BASE+g*w_beats*16,g) for g in range(ROW_GROUPS)]
    reads=activations+[(address,w_beats) for address,g in weights]*(1 if pair else POSITIONS)
    return dict(act_beats=a_beats*POSITIONS,weight_beats=w_beats*ROW_GROUPS*(1 if pair else POSITIONS),
                output_beats=POSITIONS*ROW_GROUPS,requests=len(reads),bursts=sum(burst_count(*r) for r in reads),
                lane_rows=POSITIONS*ROW_GROUPS*ROWS_PER_GROUP,
                lane_blocks=POSITIONS*ROW_GROUPS*ROWS_PER_GROUP*(640//32))

if __name__=="__main__":
    receipt=json.loads(Path(sys.argv[1]).read_text())
    for row in receipt['results']:
        expected=contract(row['pair'])
        assert all(row[k]==v for k,v in expected.items()),(row,expected)
        assert row['compute_cycles']==928 # 32 rows × (1 prime + 20 blocks + 8 result/reduction clocks)
        if row['mode']==0:
            timed_reads=row['act_beats']+row['weight_beats']+6*row['bursts']+row['requests']
            writes=(4+1)*row['output_beats']
            assert row['read_service']==timed_reads and row['write_service']==writes
            assert row['cycles']==timed_reads+writes+row['compute_cycles']
            assert row['ideal_overlap_floor']==max(timed_reads,writes,row['compute_cycles'])
    assert len(receipt['falsification'])==4
    print("PASS source-independent traffic geometry, 32 rows, timing decomposition and overlap floors")
