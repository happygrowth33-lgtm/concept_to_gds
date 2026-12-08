"""Replay two layer-0 A53 gate outputs on the exact four-port resident head."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
CAPTURE_SHA='395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2'
MATRIX_SHA='72fe9f67497a751221e1d186fdc90d9b26ba6ee3ae6cc7fc05908e996871135b'
RTL='692b0fa99a6774530a119c5d3be207e87f4090b2'
RESULT='pair stalls elapsed issue0 retire0 issue1 retire1 first_w last_w aw w b awstall wstall'.split()
HP='hp ar r activation_r arstall rstall first_r last_r first_weight_r last_weight_r peak_outstanding_bursts'.split()

def must(ok,why):
    if not ok: raise ValueError(why)
def sha(b): return hashlib.sha256(b).hexdigest()

def go(build, capture, arena, out):
    out.mkdir()
    source_paths=['designs/gemma_resident_head/rtl','designs/gemma_q8_exact/rtl',
                  'designs/kv260_live_prefill/rtl/kv_hp_reader.v','designs/gemma_fused_ffn/rtl']
    for label in source_paths:
        must(subprocess.run(['git','diff','--quiet',RTL,'--',label],cwd=ROOT).returncode==0,label)
    raw=capture.read_bytes()
    must(sha(raw)==CAPTURE_SHA,'wrong A53 capture')
    head=71072
    must(struct.unpack_from('<5I',raw,head)==(0,36,640,2048,6),'wrong record')
    data=head+20
    with arena.open('rb') as f:f.seek(3133440);weights=f.read(1392640)
    must(sha(weights)==MATRIX_SHA,'wrong packed gate weights')
    sims=[]
    fixture={}
    fixture['weights']=weights
    for p in range(2):
        fixture['act'+str(p)]=raw[data+680*p:data+680*(p+1)]+bytes(8)
        start=data+680*6+p*8192
        fixture['gold'+str(p)]=raw[start:start+8192]
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        for n,b in fixture.items(): (tmp/n).write_bytes(b)
        for stalls in [0,1]:
            for pair in [1]:
                proc=subprocess.run([build/'obj/Vop16_pair',tmp,str(pair),str(stalls)],cwd=build,
                     text=True,capture_output=True,timeout=120)
                name=f'pair{pair}-stalls{stalls}'
                (out/(name+'.log')).write_text(proc.stdout+proc.stderr)
                must(proc.returncode==0,name+': '+proc.stderr)
                rows=proc.stdout.splitlines()
                def items(line,keys):return dict(zip(keys,map(int,line.split()[1:]),strict=True))
                result=items(next(x for x in rows if x.startswith('RESULT ')),RESULT)
                result['read_ports']=[items(x,HP) for x in rows if x.startswith('HP ')]
                result['lanes']=[items(x,'lane slots first_slot first_pair last_pair pairs'.split()) for x in rows if x.startswith('LANE ')]
                result['row_pair_intervals']=[items(x,'lane clocks count'.split()) for x in rows if x.startswith('INTERVAL ')]
                result['dot_ready_without_complete_weight_block']=[items(x,'lane clocks count'.split()) for x in rows if x.startswith('WAIT ')]
                must(sum(i['count'] for i in result['dot_ready_without_complete_weight_block'])==2044,'wait histogram')
                must(len(result['lanes'])==4 and sum(i['count'] for i in result['row_pair_intervals'])==2044,'rows')
                result['weight_bytes']=16*sum(r['r']-r['activation_r'] for r in result['read_ports'])
                result['activation_bytes']=16*sum(r['activation_r'] for r in result['read_ports'])
                result['output_bytes']=result['w']*16
                must((result['weight_bytes'],result['activation_bytes'],result['output_bytes'])==
                     ((1 if pair else 2)*1392640,1376,16384),'physical traffic')
                result['a53_output_words_pass']=4096
                sims.append(result)
        # Negative scoreboard check deliberately changes only the last F32 gold word.
        broken=bytearray(fixture['gold1']);broken[-1]^=1;(tmp/'gold1').write_bytes(broken)
        proc=subprocess.run([build/'obj/Vop16_pair',tmp,'1','0'],cwd=build,capture_output=True,text=True,timeout=120)
        must(proc.returncode and 'A53 bit mismatch' in proc.stderr,'mutation escaped')
    summary={'canonical_rtl':RTL,'scope':'two private op16 layer-0 gate projections, no shared decoder or board',
           'board_capture_sha256':CAPTURE_SHA,'capture_record':{'offset':head,'graph':0,'step':36,'K':640,'rows':2048,'batch':6,'positions':[0,1],'prompt_ids':[2,818]},
           'matrix_offset':3133440,'fixture_sha256':{n:sha(b) for n,b in fixture.items()},'verilator':subprocess.check_output(['verilator','--version'],text=True).strip(),
           'binary_sha256':sha((build/'obj/Vop16_pair').read_bytes()),'runs':sims,'last_word_mutation_rejected':True,
           'architecture':'four native readers, four tagged exact pipelines, two serialized output writers'}
    (out/'receipt.json').write_text(json.dumps(summary,indent=2)+'\n')
    for row in sims:print('pair',row['pair'],'stalls',row['stalls'],'elapsed',row['elapsed'],'matrix',row['weight_bytes'],'B',row['b'])
if __name__=='__main__':go(*(Path(x).resolve() for x in sys.argv[1:]))
