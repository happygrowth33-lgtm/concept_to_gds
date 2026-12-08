"""Compare all explicit per-command output bytes and published private KV rows to the serial candidate and native A53 cuts."""
import hashlib,json,struct,sys
from pathlib import Path
from delivery import verify as verify_delivery

def check(v,e):
    if not v: raise ValueError(e)
def sha(b):return hashlib.sha256(b).hexdigest()
def cuts(path):
    data=path.read_bytes();i=0;records={}
    while i<len(data):
        p,pc,op,n=struct.unpack_from('<4I',data,i);i+=16
        check((p,pc) not in records and i+n<=len(data),'malformed/duplicate record')
        records[p,pc]=(op,data[i:i+n]);i+=n
    return records

def native(d):
    cap=d/'board/public-ffn-native'
    raw=(cap/'short.proj.bin').read_bytes()
    check(sha(raw)=='395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2','native capture')
    nodes=(cap/'short.nodes.tsv').read_bytes()
    check(sha(nodes)=='e971fb0cbc7cc6bc81d13a67882570839b41542b343dfb395e3dcd14d4b9531e','native nodes')
    graph={(int(f[0]),int(f[1])):f for f in (l.split('\t') for l in nodes.decode().splitlines())}
    i=0;out={}
    while i<len(raw):
        g,s,k,n,b=struct.unpack_from('<5I',raw,i);i+=20;stride=k//32*34
        a=raw[i:i+b*stride];i+=len(a);y=raw[i:i+b*n*4];i+=len(y)
        name=graph[g,s][7].split(':')[1];positions=list(range(6)) if b==6 else [6 if g else 5]
        check(len(positions)==b,'native batch')
        for j,p in enumerate(positions):out[p,name]=(a[j*stride:(j+1)*stride],y[j*n*4:(j+1)*n*4])
    return out
def run(d,serial,pair,out):
    a,b=cuts(serial/'cuts.bin'),cuts(pair/'cuts.bin')
    check(len(a)==3800 and a.keys()==b.keys(),'missing command outputs')
    for key in a:check(a[key]==b[key],f'serial vs pair projection or KV mismatch {key}')
    n=native(d);coverage={};measured=0
    for l in range(18):
        words=0;captures=0
        for pos in range(7):
            for role,pc in [('attn_q',5),('attn_k',6),('attn_v',7),('attn_output',25),('ffn_down',30)]:
                key=pos,f'blk.{l}.{role}.weight'
                if key not in n:continue
                activation,gold=n[key]
                check(b[pos,pc+l*30][1]==gold,f'native {key}')
                if role=='ffn_down':check(b[pos,29+l*30][1]==n[pos,f'blk.{l}.ffn_gate.weight'][0]+bytes(8),'FFN activation')
                captures+=1;words+=len(gold)//4
        check(words>0,'empty layer');coverage[l]={'native_vectors':captures,'native_fp32_words':words};measured+=words
    logs={};delivery={}
    for label,folder in [('pair',pair),('serial',serial)]:
        raw=(folder/'full.csv').read_text();summary=[l.split(',') for l in raw.splitlines() if l.startswith('summary,')]
        check(len(summary)==1 and int(summary[0][1])==3801 and 'token,0,9079' in raw and 'token,1,236761' in raw,'incomplete '+label)
        delivery[label]=verify_delivery(d,raw,b if label=='pair' else a)
        traffic=[list(map(int,l.split(',')[4:8])) for l in raw.splitlines() if l.startswith('port,')]
        total=list(map(sum,zip(*traffic)));copies=[l.split(',') for l in raw.splitlines() if l.startswith('publication,')]
        if label=='pair':
            check(len(copies)==2 and [int(v[1]) for v in copies]==[0,1] and all(v[2:4]==['1152','1152'] for v in copies),'published fence')
        copy_w=sum(int(v[2]) for v in copies);copy_b=sum(int(v[3]) for v in copies)
        tensor=d/'physical/resident-ffn4-rope-m4-img03-stage/rtl/008_gemma_tensor_axi.sv'
        check("assign m_axi_wstrb=16'hffff;" in tensor.read_text(),'copy strobe contract')
        descriptor_bytes=total[1];total[1]+=copy_w*16;total[3]+=copy_b
        logs[label]={'cycles':int(summary[0][-1]),'read_bytes':total[0],'write_bytes_including_derived_copy_payload':total[1],
            'descriptor_dynamic_strobe_write_bytes':descriptor_bytes,'copy_observed_W':copy_w,'copy_observed_B':copy_b,
            'copy_payload_bytes_from_fixed_strobe_and_accepted_W':copy_w*16,'copy_strobe_rtl_sha256':sha(tensor.read_bytes()),
            'physical_AR':total[2],'physical_B':total[3],'groups':sum(l.startswith('retire,') for l in raw.splitlines()),
            'trace_sha256':sha(raw.encode()),'cuts_sha256':sha((folder/'cuts.bin').read_bytes())}
    r={'runs':logs,'equal_per_descriptor_outputs':len(a),'equal_KV_rows':sum(v[0]==10 for v in a.values()),
       'native_layers':coverage,'native_projection_words':measured,'host_delivery':delivery,
       'scope':'Verilated full decoder/MMIO/AXI; first two prompts paired and later calls scalar; checking same primary A53 projection capture; other-position private-KV capture outside numerical comparator'}
    out.write_text(json.dumps(r,indent=2)+'\n')
    print(json.dumps(logs))
if __name__=='__main__':run(*(Path(x).resolve() for x in sys.argv[1:]))
