"""Elaborate the complete production top using the exact img03 deck and immutable dependencies."""
from pathlib import Path
import hashlib
import subprocess
import sys
here=Path(__file__).resolve().parents[2]
stage=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve()
out.mkdir()
rtl=here/'designs/gemma_decoder/rtl'
assert hashlib.sha256((stage/'memory/deck.hex').read_bytes()).hexdigest()=='c5d443cf226155362ddb5c71faf1a9a590ef8e4ff3f2446bc75ad4acbe0450a4'
files=[]
for path in sorted((stage/'rtl').glob('*')):
    name=path.name.split('_',1)[1]
    if name=="gemma_tensor_move.sv": path=here/"designs/gemma_tensor_move/rtl"/name
    if name=="kv_hp_reader.v": path=here/"designs/kv260_live_prefill/rtl"/name
    files.append(rtl/name if (rtl/name).is_file() else path)
files.extend(sorted(rtl.glob('gemma_pair*.sv')))
args=['nice','-n','15','verilator','--lint-only','--top-module','gemma_decoder_kv260','--Mdir',str(out/'obj'),'-Wno-fatal',
    '+define+GQA_FOLDED_EXP','+define+GQA_OUTPUT_LOOKAHEAD','+incdir+'+str(stage/'include'),*map(str,files)]
with (out/'lint.log').open('w') as f: subprocess.run(args,cwd=stage/'memory',stdout=f,stderr=subprocess.STDOUT,check=True)
print('PASS full gemma_decoder_kv260 elaboration',len(files),'files')
