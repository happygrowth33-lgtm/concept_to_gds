"""Build one single-threaded complete decoder simulation for pair and scalar using the frozen img03 dependencies."""
import hashlib,subprocess,sys
from pathlib import Path
here=Path(__file__).resolve().parent
root=here.parents[2]
stage=Path(sys.argv[1]).resolve();out=Path(sys.argv[2]).resolve();out.mkdir()
check=lambda x:hashlib.sha256(x.read_bytes()).hexdigest()
assert check(stage/'memory/deck.hex')=='c5d443cf226155362ddb5c71faf1a9a590ef8e4ff3f2446bc75ad4acbe0450a4'
for name in ('deck.hex','gelu_shapes.hex','gelu_groups.hex'):(out/name).symlink_to(stage/'memory'/name)
decoder=root/'designs/gemma_decoder/rtl'
src=[]
for p in sorted((stage/'rtl').glob('[0-9]*')):
    n=p.name.split('_',1)[1]
    if (decoder/n).is_file():p=decoder/n
    if n=='kv_hp_reader.v':p=root/'designs/kv260_live_prefill/rtl'/n
    if n=='gemma_tensor_move.sv':p=root/'designs/gemma_tensor_move/rtl'/n
    src.append(p)
src+=sorted(decoder.glob('gemma_pair*.sv'))
subprocess.run(['python3',here/'make_top.py',decoder/'gemma_decoder_kv260.sv',out/'observed_decoder.sv'],check=True)
cmd=['nice','-n','20','verilator','--cc','--exe','--build','-j','1','--threads','1','-O2','-CFLAGS','-std=c++17 -O2',
     '-Wno-fatal','--top-module','observed_decoder','+define+GQA_FOLDED_EXP','+define+GQA_OUTPUT_LOOKAHEAD','+incdir+'+str(stage/'include'),
     '--Mdir',str(out/'obj'),*src,out/'observed_decoder.sv',here/'ffn_system.cpp']
with (out/'build.log').open('w') as log:subprocess.run(cmd,cwd=out,stdout=log,stderr=subprocess.STDOUT,check=True)
(out/'source.sha256').write_text(''.join(f'{check(p)}  {p}\n' for p in [*src,here/'ffn_system.cpp',here/'axi_memory.hpp',out/'observed_decoder.sv',out/'deck.hex',out/'obj/Vobserved_decoder']))
