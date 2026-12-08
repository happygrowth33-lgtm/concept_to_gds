"""Numerical checks at observed cuts and A53 long-prompt ring boundaries."""
import ctypes
import json
import re
import struct
import subprocess
from pathlib import Path
from collections import Counter
from schedule import digest, first, keys, slot, require

def compile_reference(headers,out):
    expected={'attention-exact/attention_exact.h':'5ef63ae525f406673c814ef40ab7b96397bd4dac22516a4e743598b2bbb85155',
              'expf/expf_model.h':'5f4e1374a320b7f5b80cf9a8d441e28b2805a158dbb3b6e2e5516e283ac0cd4c',
              'expf/table.inc':'7ea73b113b374042a9a69eb0725fa13f5222b2c3d888a968ac3ffe0df74def57'}
    for f,sha in expected.items():require(digest((headers/f).read_bytes())==sha,'reference library changed')
    lib=out/'reference.so'
    subprocess.run(['c++','-O2','-std=c++17','-fPIC','-shared','-ffp-contract=off','-I',headers/'attention-exact',
                    '-I',headers/'expf',Path(__file__).with_name('reference.cpp'),'-o',lib],check=True)
    dll=ctypes.CDLL(str(lib));dll.projection.argtypes=[ctypes.c_void_p]*3+[ctypes.c_int]*2
    dll.flash.argtypes=[ctypes.c_void_p]*3+[ctypes.c_int,ctypes.c_void_p];dll.flash.restype=None
    dll.bridge.argtypes=[ctypes.c_void_p]*4
    return dll

def cache_stores(d,graph,actual):
    """Check the separate native SET_ROWS callback on its own operands and outputs."""
    base=d/'full-runtime-data/cache-store'
    require(json.loads((base/'ids.json').read_text())==dict(prompt_ids=[2,818,5279,529,7001,563],output_ids=[9079,236761],delivered_hex='2050617269732e'),'cache callback token sequence')
    local=(base/'short.proj.bin').read_bytes()
    require(digest(local)=='bdaaa33e87b7cd50a0f44d4a8efc0652e02390083e2df53a12015f346b63945c','separate cache projection callback')
    off=0;vproj={};rows=0;cross=0;disagreements=[];hashes=[]
    while off<len(local):
        g,s,k,n,b=struct.unpack_from('<5I',local,off);off+=20+(k//32)*34*b
        name=graph[g,s][7].split(':')[1];gold=local[off:off+4*n*b];off+=len(gold)
        if name.endswith('attn_v.weight'):vproj[g,name]=gold
    for (g,s),r in graph.items():
        if r[2]!='SET_ROWS':continue
        kind,layer=r[3].split()[0].removeprefix('cache_').split('_l');l=int(layer)
        def load(ext):
            f=base/f'read.g{g}.s{s}.{ext}';data=f.read_bytes()
            hashes.append([f.name,digest(data)]);return data
        positions=[i[0] for i in struct.iter_unpack('<q',load('rows.i64'))]
        require(positions==([6] if g else list(range(6))),'cache row indices')
        inp=load('input.f32');stored=load('stored.f16')
        require(len(inp)==len(positions)*1024 and len(stored)==len(positions)*512,'cache row sizes')
        require(b''.join(struct.pack('<e',x) for x, in struct.iter_unpack('<f',inp))==stored,'native KV half rounding')
        rows+=len(positions)
        if kind=='v':
            name=f'blk.{l}.attn_v.weight'
            require(vproj[g,name]==inp,'same capture projected V input')
            for i,p in enumerate(positions):
                prior=actual[p,name][1];this=inp[i*1024:(i+1)*1024]
                changed=sum(a!=b for a,b in zip(struct.iter_unpack('<I',prior),struct.iter_unpack('<I',this),strict=True))
                cross+=256-changed
                if changed:disagreements.append([p,l,changed])
    require(rows==252 and cross==29440,'native store coverage or cross-run drift changed')
    return dict(native_k_and_v_rows=rows,half_words_equal=rows*256,same_capture_v_f32_words_equal=rows*128,
                primary_vs_separate_v_f32_words_equal=cross,primary_vs_separate_v_differences_position_layer_words=disagreements,
                file_digest_list_sha256=digest(json.dumps(sorted(hashes)).encode()),projection_sha256=digest(local))

def read_cuts(d,manifest,lib):
    capture=d/'board/public-ffn-native';blob=(capture/'short.proj.bin').read_bytes()
    require(digest(blob)=='395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2','native callback changed')
    nodes=(capture/'short.nodes.tsv').read_bytes()
    require(digest(nodes)=='e971fb0cbc7cc6bc81d13a67882570839b41542b343dfb395e3dcd14d4b9531e','native graph changed')
    graph={(int(f[0]),int(f[1])):f for f in (l.split('\t') for l in nodes.decode().splitlines())}
    tensors={i['name']:i for i in manifest['tensors']}
    counts=Counter();actual={};off=0;record_info=[];argmax=[];per_role=Counter()
    seg=d/'full-runtime-data/segments'
    files={n:(seg/(n+'.bin')).open('rb') for n in ('head','projections')}
    try:
        while off<len(blob):
            g,s,k,n,b=struct.unpack_from('<5I',blob,off);off+=20
            node=graph[g,s];require(node[2]=='MUL_MAT','op in callback')
            name=node[7].split(':')[1];name='token_embd.weight' if name=='output.weight' else name
            tensor=tensors[name];f=files[tensor['segment']];f.seek(tensor['offset']);w=f.read(tensor['length'])
            require(digest(w)==tensor['sha256'] and tensor['shape']==[k,n],'weight provenance or shape')
            stride=k//32*34
            act=blob[off:off+b*stride];off+=len(act)
            gold=blob[off:off+b*n*4];off+=len(gold)
            positions=list(range(6)) if b==6 else [6 if g else 5]
            require(len(positions)==b,'unexpected native batch')
            for i,p in enumerate(positions):
                x=act[i*stride:(i+1)*stride];y=gold[i*n*4:(i+1)*n*4]
                require(lib.projection(w,x,y,k,n)==0,f'native FP32 mismatch {name} pos {p}')
                actual[p,name]=(x,y);counts['fp32']+=n;counts['vectors']+=1
                per_role[name.split('.')[-2] if name.startswith('blk.') else 'head']+=n
                if n==262144:
                    scores=struct.unpack('<262144f',y);argmax.append([p,max(range(n),key=scores.__getitem__)])
            record_info.append([g,s,name,b,n,k])
    finally:
        for f in files.values():f.close()
    require(len(record_info)==254 and argmax==[[5,9079],[6,236761]],'native head IDs/records')
    run=d/'hp0-readline-r19-run/24-12'
    x=(run/'ffn-in.bin').read_bytes();y=(run/'ffn-out.bin').read_bytes()
    table=(d/'board/gelu/target.bin').read_bytes()
    require(digest(table)=='b3975a17289009855950c7c44d48f1ac60111f2db173b8d575e4fdc93adec828','native A53 GELU table')
    checked=0;unavailable=[]
    for p in range(7):
        for layer in range(18):
            if (p,f'blk.{layer}.ffn_gate.weight') not in actual:
                unavailable.append([p,layer]);continue
            g=actual[p,f'blk.{layer}.ffn_gate.weight'][0]; down=actual[p,f'blk.{layer}.ffn_down.weight'][1]
            i=p*18+layer
            require(x[i*688:(i+1)*688]==g+bytes(8) and y[i*2560:(i+1)*2560]==down,'full-device FFN cut mismatch')
            up=actual[p,f'blk.{layer}.ffn_up.weight'];gate=actual[p,f'blk.{layer}.ffn_gate.weight']
            require(g==up[0] and lib.bridge(gate[1],up[1],table,actual[p,f'blk.{layer}.ffn_down.weight'][0])==0,'GEGLU quantized input')
            checked+=1
    require(len(x)==126*688 and len(y)==126*2560 and checked==121,'FFN capture coverage')
    fixture=d/'ffn4-exact-run/sys-fixture';watches=0
    for p,token in enumerate([2,818,5279,529,7001,563,9079]):
        for pc in (4,5):
            native=actual[p,'blk.0.attn_q.weight'][pc-4]+(bytes(8) if pc==4 else b'')
            watcher=fixture/f'watch-{token}-{pc}.bin'
            if watcher.exists():
                require(native==watcher.read_bytes(),'early projection watcher');watches+=1
    return {'cache_store_callback':cache_stores(d,graph,actual),'native_records':len(record_info),'numerically_recomputed_vectors':counts['vectors'],'fp32_words_equal':counts['fp32'],
            'fp32_words_by_role':dict(per_role),'argmax':argmax,'ffn_integrated_input_output_pairs':checked,
            'native_post_GEGLU_Q8_bytes_checked':checked*2176,'pruned_ffn_positions_layers':unavailable,'crosschecked_early_watchers':watches,
            'ffn_dump_hashes':[digest(x),digest(y)],'native_sha256':digest(blob)}

def boundary(d,lib):
    root=d/'board/a53-private/evidence'
    log=(root/'fresh-long.flash.jsonl').read_bytes();raw=(root/'fresh-long.flash.bin').read_bytes()
    require(digest(log)=='f65f8fe03b52744c7bc6f16be82e47b7fa0f23272f340b0ff5dfb57fc839f536' and
            digest(raw)=='7d0764a57e75f8d9bdaaa0733c09fc01bf6f6e3f066205280b135cefcc86c4ce','A53 boundary binding')
    by_layer={};masks=0
    for rec in map(json.loads,log.splitlines()):
        if rec['phase']=='warmup':continue
        l=rec['layer']
        for r in rec['mask_rows']:
            p=r['q']
            if p not in [510,511,512]: continue
            require((r['lowest_slot'],r['highest_slot'],r['visible'])==(first(l,p),p,len(keys(l,p))),'native mask');masks+=1
            if 'binary_offset' not in r: continue
            n=r['visible'];i=r['binary_offset'];record=raw[i:i+r['binary_bytes']]
            require(len(record)==8192+1024*n,'Flash payload length')
            q=record[:4096];ks=record[4096:4096+512*n];vs=record[4096+512*n:-4096]
            rows=[(ks[j*512:(j+1)*512],vs[j*512:(j+1)*512]) for j in range(n)]
            by_layer[l,p]=(q,rows,record[-4096:])
    def score(q,rows):
        buf=ctypes.create_string_buffer(4096);k=b''.join(x[0] for x in rows);v=b''.join(x[1] for x in rows)
        lib.flash(q,k,v,len(rows),buf); return buf.raw
    results=[]
    for l in [4,5,17]:
        q0,h0,g0=by_layer[l,511];q1,h1,g1=by_layer[l,512]
        mem={slot(l,p):row for p,row in zip(keys(l,511),h0,strict=True)}
        read=lambda pos:[mem[slot(l,p)] for p in keys(l,pos)]
        require(score(q0,read(511))==g0,'first query native numeric mismatch')
        mem[slot(l,512)]=h1[-1]
        require(read(512)==h1 and score(q1,read(512))==g1,'second query/native shared KV mismatch')
        corrupt=score(q0,read(511) if l==4 else read(511)+[h1[-1]])
        neq=sum(a!=b for a,b in zip(struct.unpack('<1024I',corrupt),struct.unpack('<1024I',g0)))
        require(neq>0,'future/overwritten key negative escaped')
        results.append({'layer':l,'positions':[511,512],'words_equal':2048,'negative':'early ring overwrite' if l==4 else 'future K/V',
                        'negative_changed_fp32':neq,'position511_gold_sha256':digest(g0),'position512_gold_sha256':digest(g1)})
    require(masks==54,'missing layer mask evidence')
    return {'long_prompt_flash_sha256':digest(raw),'all_layer_boundary_mask_rows':masks,'samples':results,
            'position510':'all 18 masks captured; no Q/output snapshot in this boundary capture'}
