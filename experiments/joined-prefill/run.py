"""Compare every issued position/index against frozen schedule and run native paired layer-zero endpoints."""
import gzip,hashlib,importlib.util,json,struct,subprocess,sys,tempfile
from pathlib import Path
here=Path(__file__).resolve().parent
root=here.parents[1]
D=Path(sys.argv[1]).resolve()
stage=D/'physical/resident-ffn4-rope-m4-img03-stage'
out=Path(sys.argv[2]).resolve();out.mkdir()
def sha(b):return hashlib.sha256(b).hexdigest()
def check(v,w):
    if not v: raise ValueError(w)
run=out/'sim';run.mkdir()
for name in ('deck.hex','gelu_shapes.hex','gelu_groups.hex'):
    (run/name).symlink_to(stage/'memory'/name)
native=root/'designs/gemma_decoder/rtl'
needed={'gemma_q8_exact.sv','gemma_body_writer.sv','gemma_resident_head.sv','gemma_ffn_pairs.sv','gemma_head_lane.sv',
    'pfl_fused_input.v','ffn_div.sv','ffn_gelu_compact.sv','gemma_ffn_bridge.sv','iNToRecFN.v'}
dep=[p for p in sorted((stage/'rtl').glob('[0-9]*')) if (12<=int(p.name[:3])<=22) or p.name.split('_',1)[1] in needed and int(p.name[:3]) not in range(23,42)]
args=['nice','-n','15','verilator','--cc','--exe','--build','-j','1','--threads','1','-O2','-CFLAGS','-O1 -std=c++17',
    '-Wno-fatal','--top-module','joined_tb','--Mdir',str(run/'obj'),'-I'+str(stage/'include'),*dep,native/'gemma_decoder.v',
    root/'designs/kv260_live_prefill/rtl/kv_hp_reader.v',*sorted(native.glob('gemma_pair*.sv')),here/'joined_tb.sv',here/'bench.cpp']
with (out/'build.log').open('w') as log: subprocess.run(args,cwd=run,stdout=log,stderr=subprocess.STDOUT,check=True)
deck=json.loads(gzip.decompress((here.parent/'prefill-schedule/evidence/deck.json.gz').read_bytes()))
spec=importlib.util.spec_from_file_location('model',here.parent/'prefill-schedule/schedule.py')
model=importlib.util.module_from_spec(spec);spec.loader.exec_module(model)
raw=(D/'board/public-ffn-native/short.proj.bin').read_bytes()
check(sha(raw)=='395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2','capture')
index=json.loads((D/'full-runtime/experiments/kv260-full-runtime/projection-index.json').read_text())
jobs={e['step']:e for e in index['jobs'] if e['graph']==0}
hashes={4: '3f056ad37f46b3cdef5b3f0cd8341f270206405650a72fff4c7989b1dc34149f', 10: '42f06cb0363cd7c7e4dd366b1839c50ca8e712f02c50b0ec947d84098ccb6f04', 15: '60b7bf37a175f9cb92b86083f469cd6f1c4cd8308806deb193633a49c013ed53', 30: '06e0beb5f2a3fd2e7ea1cc528c937acba9bb088767fcd8841a442faa83a8cf45', 36: '72fe9f67497a751221e1d186fdc90d9b26ba6ee3ae6cc7fc05908e996871135b', 37: 'deb7f3178276dae4ffc1b33b9fe14e558295fd8185e4c2bd909a3c0173e9bf18', 39: 'aeec609955ec01a1982daa69a0f2a3d3fa203bff36a09334170b32fcc62466f6'}
mapping={4:(5,0),10:(6,0),15:(7,0),30:(25,0),36:(30,0),37:(30,1),39:(30,2)}
with tempfile.TemporaryDirectory() as folder:
    tmp=Path(folder);i=0;files={}
    while i<len(raw):
        graph,step,k,n,b=struct.unpack_from('<5I',raw,i);i+=20;xbytes=k//32*34;ybytes=n*4
        xs=raw[i:i+b*xbytes];i+=b*xbytes;ys=raw[i:i+b*ybytes];i+=b*ybytes
        if not graph and step in mapping:
            pc,phase=mapping[step];j=jobs[step];w=deck['ops'][pc]['words'];offset=w[5]&0xfffffff
            if pc==30:offset=offset+1392640*phase if phase<2 else w[6]&0xfffffff
            with (D/'full-runtime-data/segments/projections.bin').open('rb') as f:f.seek(offset);weights=f.read(n*xbytes)
            check(offset==j['weight_offset'] and sha(weights)==hashes[step], 'matrix '+str(pc))
            files[f'w{pc}-{phase}']=weights
            for h in range(2):
                if phase==0:files[f'a{pc}-{h}']=xs[h*xbytes:(h+1)*xbytes]+bytes((-xbytes)%16)
                if (pc!=30 or phase==2):files[f'y{pc}-{h}']=ys[h*ybytes:(h+1)*ybytes]
            if step==39:break
    for name,blob in files.items():(tmp/name).write_bytes(blob)
    for mode in [0,1]:
        proc=subprocess.run(['nice','-n','15',run/'obj/Vjoined_tb',tmp,str(mode)],cwd=run,capture_output=True,text=True)
        (out/f'mode{mode}.log').write_text(proc.stdout+proc.stderr);check(proc.returncode==0,proc.stderr)
        seen=[tuple(map(int,l.split()[1:4])) for l in proc.stdout.splitlines() if l.startswith('CMD ')]
        g=model.groups(deck,[0,1],{1},True)+model.groups(deck,[2],{2},False)
        want=[(0,0,0)]+[(items[0][0],items[0][1],int(kind=='shared-weight')) for kind,items in g]
        check(seen==want,'frozen all-layer dispatch differs')
        cuts=[l for l in proc.stdout.splitlines() if l.startswith('CUT ')]
        check(len(cuts)==5,'five cut results')
        print(mode,*cuts,sep='\n')
    r={'fixture_sha256':{n:sha(b) for n,b in files.items()},'capture_sha256':sha(raw),
       'deck_sha256':sha((run/'deck.hex').read_bytes()),'expected_physical_dispatches':len(want),
       'scope':'all ROM descriptors ordered; real numerical layer-0 Q/K/V/O and fused FFN; other endpoints and KV-copy acknowledgement abstracted in this bench',
       'runs':{str(m):sha((out/f'mode{m}.log').read_bytes()) for m in (0,1)}}
    (out/'receipt.json').write_text(json.dumps(r,indent=2)+'\n')
