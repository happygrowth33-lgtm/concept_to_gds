"""Score direct board observations, separate native Mac capture, and frozen AGY reconstruction."""
import argparse
import ctypes
import hashlib
import importlib.util
import json
import shutil
import struct
import tempfile
from pathlib import Path
from projection import cuts

def sha(x):return hashlib.sha256(x).hexdigest()
def must(ok,detail):
    if not ok:raise ValueError(detail)
def deltas(a,b,fmt):
    must(len(a)==len(b),'unequal vector length')
    return [i for i,(x,y) in enumerate(zip(struct.iter_unpack(fmt,a),struct.iter_unpack(fmt,b))) if x!=y]
def score(d,raw):
    agy=d.parent/'kv260-agy-vword-audit-r34'
    must(sha((agy/'reproduce.py').read_bytes())=='9ed1e0ec4cfa9f998702eedd5cbda5c8fc9d726860ceb594141b431bcfd5270d','AGY loader')
    must(sha((agy/'layer14_repro.cpp').read_bytes())=='b2353241dfb7908cc2ba751f8c8f3d911e97167397e8a085e9ad687a03791964','AGY oracle')
    spec=importlib.util.spec_from_file_location('r34_operators',agy/'reproduce.py')
    model=importlib.util.module_from_spec(spec);spec.loader.exec_module(model)
    model.verify_pinned_inputs()
    primary=d/'board/public-ffn-native';mac=d/'full-runtime-data/cache-store'
    orig=cuts(primary/'short.proj.bin');macproj=cuts(mac/'short.proj.bin')
    blob=lambda name:(raw/name).read_bytes()
    with (raw/'run.stdout').open() as f:
        replay={line.split()[1]:line.split()[0] for line in list(f)[:2]}
    for name,h in replay.items():must(sha((primary/name).read_bytes())==h,'original native file '+name)
    tokens=json.loads(blob('short.result.json'));must(tokens==json.loads((primary/'short.result.json').read_bytes()),'IDs and delivery')
    observed={}
    for step,src,kind in [(580,576,'K'),(582,577,'V')]:
        pre=blob(f's{src}.f32');inp=blob(f's{step}.input.f32');stored=blob(f's{step}.stored.f16')
        must(len(inp)==6144 and pre==inp and struct.unpack('<6q',blob(f's{step}.rows.i64'))==tuple(range(6)),kind+' producer and row addresses')
        rounded=b''.join(struct.pack('<e',x) for x, in struct.iter_unpack('<f',inp))
        must(rounded==stored,kind+' stored FP16 conversion')
        mac_in=(mac/f'read.g0.s{step}.input.f32').read_bytes();mac_half=(mac/f'read.g0.s{step}.stored.f16').read_bytes()
        changed=deltas(stored,mac_half,'<H')
        observed[kind]={'input_words':len(inp)//4,'stored_words':len(stored)//2,'a53_vs_mac_input_differences':len(deltas(inp,mac_in,'<I')),
                        'a53_vs_mac_half_differences_indices':changed,'row_positions':list(range(6))}
    must(blob('s577.f32')==blob('s577.proj.f32')==orig['s577.proj.f32']==macproj['s577.proj.f32'],'V projection to actual store')
    idx=2*256+42;offset=2*1088+416
    ka=struct.unpack_from('<I',blob('s576.f32'),4*idx)[0];ha=struct.unpack_from('<H',blob('s580.stored.f16'),2*idx)[0]
    km=struct.unpack_from('<I',(mac/'read.g0.s580.input.f32').read_bytes(),4*idx)[0]
    hm=struct.unpack_from('<H',(mac/'read.g0.s580.stored.f16').read_bytes(),2*idx)[0]
    must((ka,ha,km,hm)==(0x3eadafff,0x356d,0x3eadb000,0x356e),'specific RoPE coordinate')
    qb=blob('s591.q8');mq=macproj['s591.q8']
    must(qb==orig['s591.q8'] and len(qb)==6528 and deltas(qb,mq,'B')==[offset] and (qb[offset],mq[offset])==(46,45),'Q8 disagreement')
    mac_k=(mac/'read.g0.s580.input.f32').read_bytes();mac_h=(mac/'read.g0.s580.stored.f16').read_bytes()
    records=model.parse_records((primary/'short.proj.bin').read_bytes())
    tensor={z['name']:z for z in json.loads((d/'full-runtime/experiments/kv260-full-runtime/manifest.json').read_bytes())['tensors']}
    def norm(name):
        entry=tensor['blk.14.attn_'+name+'_norm.weight']
        with (d/'full-runtime-data/segments/vectors.bin').open('rb') as f:
            f.seek(entry['offset']);v=f.read(entry['length'])
        must(sha(v)==entry['sha256'] and len(v)==1024,name+' norm tensor');return v
    args=[records[i][6] for i in [98,99,100]]+[norm('q'),norm('k'),(d/'board/tables2048/rope-local.bin').read_bytes()[:6144]]
    ablation={}
    with tempfile.TemporaryDirectory() as temp:
        model.HERE=Path(temp);shutil.copyfile(agy/'layer14_repro.cpp',model.HERE/'layer14_repro.cpp')
        lib=model.build_library()
        for label,flags in [('fused_board',[1,1,1,1,1]),('unfused_mac',[0,0,0,0,0]),('only_k_fma',[0,1,0,0,0])]:
            report=model.Layer14Result()
            lib.eval_layer14_variant(*args,blob('s576.f32'),blob('s580.stored.f16'),qb,mq,*flags,ctypes.byref(report))
            ablation[label]={'vs_direct_A53_Kcur_F32_diff':report.k_f32_diffs_vs_mac_capture,
                'vs_direct_A53_Kstore_F16_diff':report.k_f16_diffs_vs_mac_capture,
                'vs_direct_A53_s591_Q8_bytes_diff':report.act_byte_diffs_vs_a53,'vs_Mac_s591_Q8_bytes_diff':report.act_byte_diffs_vs_mac,
                'reconstructed_attention_word_p2_d390':hex(report.fattn_p2_d390_bits)}
    must(ablation['fused_board']['vs_direct_A53_s591_Q8_bytes_diff']==0 and ablation['fused_board']['vs_direct_A53_Kstore_F16_diff']==0,'AGY reconstruction against direct board')
    files=sorted(n for n in raw.iterdir() if n.name.startswith(('s576.','s577.','s580.','s582.','s591.')))
    identity={Path(x.split()[1]).name:x.split()[0] for x in (raw/'identity.sha256').read_text().splitlines()}
    mapped={Path(x.split()[1]).name:x.split()[0] for x in (raw/'mapped.sha256').read_text().splitlines()}
    for n in identity:
        if n.startswith('lib'):must(identity[n]==mapped[n], 'mapped DSO identity')
    return {'scope':'short CPU-only A53 endpoint observation in original capture process; no downstream ablation on board',
        'time_utc':[blob(k).decode().strip() for k in ('start.utc','end.utc')],'boot_id':blob('boot-id').decode().strip(),
        'kernel':blob('kernel').decode().strip(),'gdb':blob('gdb-version').decode().strip(),'checked_digest':identity,'mapped_dso':mapped,
        'primary_replay':replay,'tokens':tokens,'callback_metadata':json.loads(blob('callback.json')),
        'captured_bytes':{p.name:{'bytes':p.stat().st_size,'sha256':sha(p.read_bytes())} for p in files},
        'direct':observed,'coordinate':dict(position=2,kdim=42,A53_Kcur=hex(ka),A53_Kstore=hex(ha),Mac_Kcur=hex(km),Mac_Kstore=hex(hm),
            s591_bytes_equal_to_pinned_A53=len(qb),s591_bytes_equal_to_Mac=len(qb)-1,s591_only_difference_offset=offset,
            s591_q8_A53=qb[offset],s591_q8_Mac=mq[offset],s591_q8_block=12,s591_q8_element=6,scale_F16=hex(struct.unpack_from('<H',qb,2*1088+12*34)[0])),
        'offline_reconstruction':ablation,'mac_projection_sha256':sha((mac/'short.proj.bin').read_bytes())}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('campaign',type=Path);p.add_argument('private_capture',type=Path);p.add_argument('receipt',type=Path)
    a = p.parse_args()
    result = score(a.campaign.resolve(), a.private_capture.resolve())
    original_bytes = (json.dumps(result, indent=2, sort_keys=True) + '\n').encode()
    original_digest = sha(original_bytes)
    must(original_digest == '195fe0b658b8c773ed0332fd7912febc7025415763f865679a7f09ce0ce015f0',
         'original direct-observation receipt')
    del result['boot_id']
    result['original_receipt_sha256'] = original_digest
    a.receipt.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
