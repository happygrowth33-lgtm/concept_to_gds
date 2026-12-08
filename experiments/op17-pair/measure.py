"""Check two complete fused FFNs using raw, independent board callback records."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile

PARENT='c981f965e3dd10fd44aca2595f95ce2adf1580f4'
SILICON='692b0fa99a6774530a119c5d3be207e87f4090b2'
HERE=Path(__file__).resolve().parent
MATRICES=[
    ('gate',3133440,'72fe9f67497a751221e1d186fdc90d9b26ba6ee3ae6cc7fc05908e996871135b'),
    ('up',4526080,'deb7f3178276dae4ffc1b33b9fe14e558295fd8185e4c2bd909a3c0173e9bf18'),
    ('down',1740800,'aeec609955ec01a1982daa69a0f2a3d3fa203bff36a09334170b32fcc62466f6')]
def sha(b): return hashlib.sha256(b).hexdigest()
def check(b, reason):
    if not b: raise ValueError(reason)

def fixture(capture,arena,table):
    raw=capture.read_bytes()
    check(sha(raw)=='395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2','A53 capture digest')
    nodes=(capture.parent/'short.nodes.tsv').read_bytes()
    check(sha(nodes)=='e971fb0cbc7cc6bc81d13a67882570839b41542b343dfb395e3dcd14d4b9531e','A53 graph nodes')
    for step,name in [(36,'ffn_gate-0'),(37,'ffn_up-0'),(38,'ffn_geglu-0'),(39,'ffn_out-0')]:
        row=next(l.split('\t') for l in nodes.decode().splitlines() if l.startswith(f'0\t{step}\t'))
        check(row[3]==name,'A53 graph stage')
    request=(capture.parent/'short.result.json').read_bytes()
    check(sha(request)=='13c245460821be64067c674caa74a317d517fc0bfb213cad1c06648a2e09e559','A53 prompt file')
    prompt=json.loads(request)['prompt_ids']
    check(prompt==[2,818,5279,529,7001,563],'A53 prompt IDs')
    table=table.read_bytes()
    check(sha(table)=='b3975a17289009855950c7c44d48f1ac60111f2db173b8d575e4fdc93adec828','A53 GELU table')
    files={}; records={}; off=0
    while off<len(raw):
        start=off; graph,step,k,n,b=struct.unpack_from('<5I',raw,off);off+=20
        xbytes=k//32*34; ybytes=n*4
        x=raw[off:off+b*xbytes];off+=len(x); y=raw[off:off+b*ybytes];off+=len(y)
        if graph or step not in (36,37,39): continue
        name={36:'gate',37:'up',39:'down'}[step]
        check(b==6 and ((k,n)==(640,2048) if step!=39 else (k,n)==(2048,640)),'projection shape')
        records[name]={'offset':start,'step':step,'K':k,'rows':n,'batch':b}
        for p in range(2):
            xs=x[p*xbytes:(p+1)*xbytes];ys=y[p*ybytes:(p+1)*ybytes]
            files[name+str(p)]=ys
            if step==36:files['act'+str(p)]=xs+bytes(8)
            if step==37:check(files['act'+str(p)]==xs+bytes(8),'gate/up activation identity')
            if step==39:files['hidden'+str(p)]=xs;files['final'+str(p)]=ys
        if step==39: break
    check(len(records)==3,'three native projection records')
    for p in range(2):
        prod=b''
        for (g,), (u,) in zip(struct.iter_unpack('<f',files['gate'+str(p)]),
                              struct.iter_unpack('<f',files['up'+str(p)]),strict=True):
            if g<=-10: value=0.0
            elif g>=10: value=g*u
            else:
                i=struct.unpack('<H',struct.pack('<e',g))[0]
                gelu=struct.unpack_from('<e',table,2*i)[0]
                value=gelu*u
            prod+=struct.pack('<f',value)
        files['product'+str(p)]=prod
    with arena.open('rb') as f:
        for i,(name,offset,h) in enumerate(MATRICES):
            f.seek(offset);w=f.read(1392640);check(sha(w)==h,name+' matrix');files['w'+str(i)]=w
    return files,{'native_capture_sha256':sha(raw),'native_graph_sha256':sha(nodes),'prompt_ids':prompt,
        'native_table_sha256':sha(table),'native_records':records,'fixture_sha256':{n:sha(b) for n,b in files.items()}}

LAYOUT={'RESULT':'pair mode elapsed issue0 retire0 issue1 retire1 first_w last_w aw w b aw_stall w_stall',
        'HP':'port ar r activation_r ar_stalls r_stalls first_r last_r first_weight_r last_weight_r peak',
        'TRAFFIC':'phase port ar r','STAGE':'position gate_first gate_last up_first up_last down_first down_last hidden_first hidden_last first_visible last_visible last_b head_retired',
        'CONTENTION':'hp2_blocked_clocks'}

def source_binding():
    designs=HERE.parents[1]/'designs'
    lane=designs/'gemma_q8_exact/rtl'; hh=designs/'gemma_resident_head/rtl'; ff=designs/'gemma_fused_ffn/rtl'
    paths=[*sorted((lane/'hardfloat').glob('*.v')),*sorted((lane/'hardfloat').glob('*.vi')),lane/'gemma_q8_exact.sv',
           *sorted(hh.glob('*.sv')),designs/'kv260_live_prefill/rtl/kv_hp_reader.v',
           *(ff/x for x in ['pfl_fused_input.v','ffn_div.sv','ffn_gelu_compact.sv','gemma_ffn_bridge.sv','ffn_numeric.svh','gelu_groups.hex','gelu_shapes.hex'])]
    source={}
    for path in paths:
        key=path.relative_to(designs.parent).as_posix(); raw=path.read_bytes()
        check(raw==subprocess.check_output(['git','show',SILICON+':'+key],cwd=designs.parent),'canonical source '+key)
        source[key]=sha(raw)
    def fabric(code):
        return code[code.index('    reg [1:0] phase;'):code.index('    for(genvar h=0;h<2;h=h+1)')]
    parent=subprocess.check_output(['git','show',PARENT+':experiments/op16-pair/op16_pair.sv'],text=True,cwd=designs.parent)
    preserved=fabric(parent)
    check(preserved==fabric((HERE/'op17_pair.sv').read_text()),'parent multicast changed')
    return {'canonical_dependencies':source,'unchanged_multicast_source_sha256':sha(preserved.encode())}

def go(build,capture,arena,table,descriptor,out):
    out.mkdir(parents=True)
    paths=['designs/gemma_resident_head/rtl','designs/gemma_q8_exact/rtl','designs/kv260_live_prefill/rtl/kv_hp_reader.v','designs/gemma_fused_ffn/rtl']
    subprocess.run(['git','diff','--quiet',SILICON,'--',*paths],cwd=HERE.parents[1],check=True)
    files,binding=fixture(capture,arena,table);runs=[]; negatives=[]
    desc=descriptor.read_bytes()
    check(sha(desc)=='1af85cc6e04cf50eed06d50121afc1edfaf92a982e343a7523deebf9066c8441','resolved descriptor set')
    selected=[list(map(int,line.split())) for line in desc.splitlines() if line.split()[:2] in ([b'0',b'30'],[b'1',b'30'])]
    for pos in range(2):
        check(selected[pos]==[pos,30,17,0,0,640,640,0x20003000,0x01000000+3133440,0x01000000+1740800,
                              0x2000f000,4178608,2560,0,pos+1],'resolved descriptor')
    binding['decoder_contract']={'expected_tsv_sha256':sha(desc),'positions':selected,'harness_position1_scratch':[0x20003400,0x20011000]}
    immutable=source_binding()
    binary=build/'obj/Vop17_pair'
    for rom in ['gelu_groups.hex','gelu_shapes.hex']:
        check((build/rom).read_bytes()==(HERE.parents[1]/'designs/gemma_fused_ffn/rtl'/rom).read_bytes(),'staged ROM')
    with tempfile.TemporaryDirectory() as tmp:
        temp=Path(tmp)
        for n,b in files.items():(temp/n).write_bytes(b)
        def test(pair,mode):
            return subprocess.run([binary,temp,str(pair),str(mode)],cwd=build,text=True,capture_output=True,timeout=180)
        for mode in [0,1,2]:
            for pair in [0,1]:
                p=test(pair,mode);name=f'pair{pair}-mode{mode}'
                (out/(name+'.log')).write_text(p.stdout+p.stderr)
                check(p.returncode==0,name+' '+p.stderr)
                rows={k:[] for k in LAYOUT}
                for line in p.stdout.splitlines():
                    k,*v=line.split()
                    if k in rows:rows[k].append(dict(zip(LAYOUT[k].split(),map(int,v),strict=True)))
                r,=rows['RESULT'];ports=rows['HP'];phases=rows['TRAFFIC'];stages=rows['STAGE']
                check(len(ports)==4 and len(phases)==12 and len(stages)==2,'coverage rows')
                check(r['mode']==mode and r['pair']==pair and r['aw']==r['b'] and r['w']==320,'writes')
                check(sum(h['activation_r'] for h in ports)==86,'activation read bytes')
                check(sum(x['r'] for x in phases)*16==1392640*3*(1 if pair else 2),'read weight bytes')
                for s in stages:check(s['last_visible']<s['last_b']<s['head_retired'],'visibility/B/retirement')
                runs.append({**r,'ports':ports,'phases':phases,'stages':stages,**rows['CONTENTION'][0]})
                print(name,r['elapsed'],flush=True)
        for key,message in [('hidden1','A53 GEGLU Q8 block mismatch'),('final1','A53 final output mismatch')]:
            changed=bytearray(files[key]);changed[-1]^=1;(temp/key).write_bytes(changed)
            p=test(1,0);check(p.returncode and message in p.stderr,key+' mutation escaped')
            (temp/key).write_bytes(files[key]);negatives.append({'mutated':key,'bit':'last byte bit 0','exit':p.returncode,'observed':p.stderr.strip()})
    receipt={'parent':PARENT,'native_head_source':SILICON,'source_binding':immutable,'binding':binding,'runs':runs,'negatives':negatives,
             'binary_sha256':sha(binary.read_bytes()),'tools':subprocess.check_output(['verilator','--version'],text=True).strip(),
             'each_run_comparisons':{'gate_fp32':4096,'up_fp32':4096,'geglu_product_fp32_table_model':4096,
                 'post_geglu_q8_blocks':128,'post_geglu_q8_bytes':4352,'down_trace_fp32':1280,'down_external_fp32':1280},
             'scope':'layer 0, two prefill positions, private op17 two-head harness, successful responses'}
    (out/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for n in ['build','capture','arena','gelu_table','resolved_tsv','out']:p.add_argument(n,type=Path)
    go(*(v.resolve() for v in vars(p.parse_args()).values()))
