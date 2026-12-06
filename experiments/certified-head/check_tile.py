"""Compare sampled real row streams with a supplied tile source tree; requires Icarus."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import numpy as np
from replay import Q8, VOCAB, BLOCKS, MODEL_HASH, q40_bounds, verify_file

here=Path(__file__).resolve().parent
model,rtldir=map(Path,sys.argv[1:3])
verify_file(model,MODEL_HASH)
w=np.memmap(model,Q8,mode='r',offset=6527680,shape=(VOCAB,BLOCKS))
cases=json.loads((here/'q8-cases.json').read_text())
measure=json.loads((here/'measured.json').read_text())
expected=[]
with tempfile.TemporaryDirectory() as tmp:
    t=Path(tmp)
    with (t/'weights.hex').open('w') as out:
        for i,(case,row) in enumerate(zip(cases,measure['calls'])):
            ids=[133031, row['q40_top2'][1][0], 193201, row['q40_top2'][0][0]]
            assert len(set(ids))==4
            act=np.zeros(BLOCKS,dtype=Q8)
            act['scale']=np.array(row['activation_scales_f16_bits'],dtype='<u2').view('<f2')
            act['q']=np.frombuffer(base64.b64decode(case['q8']),dtype='i1').reshape(BLOCKS,32)
            payload=act.tobytes()+bytes(8)+w[ids].tobytes()
            assert len(payload)==213*16
            for b in range(0,len(payload),16):
                out.write(payload[b:b+16][::-1].hex()+'\n')
            scores=q40_bounds(w[ids],act['scale'],act['q'].astype(np.int16),0)[0]
            for rank,idx in enumerate(np.argsort(-scores,kind='stable')):
                expected.append([i,rank,int(idx),int(scores[idx])])
    sources=['kv_q8_block.v','kv_q8_head_tile.v']
    hashes={}
    for name in sources:
        src=(rtldir/name).read_bytes()
        (t/name).write_bytes(src)
        hashes[name]=hashlib.sha256(src).hexdigest()
    subprocess.run(['iverilog','-g2012','-s','slice_tb','-o','sim',*sources,str(here/'slice_tb.sv')],cwd=t,check=True)
    run=subprocess.run(['vvp','sim'],cwd=t,capture_output=True,text=True,timeout=20,check=True)
    actual=[list(map(int,line.split()[1:])) for line in run.stdout.splitlines() if line.startswith('score ')]
    assert actual==expected, (actual[:4],expected[:4])
    print(json.dumps({'calls':len(cases),'rows_checked':len(actual),'scope':'four selected rows per call, 32 calls; contiguous tile-local index', 'rtl_sha256':hashes},indent=2))
