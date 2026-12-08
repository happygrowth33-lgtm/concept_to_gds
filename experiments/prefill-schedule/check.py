"""Generate and check an all-layer pair schedule. Operates entirely offline."""
import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path
from schedule import EPOCH, Session, Violation, accept_retire, digest, first, require, simulate, keys
from numeric import boundary, compile_reference, read_cuts

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
BASE=[0x01000000,0x09000000,0x10000000,0x20000000,0x30000000,0x38000000,0x40000000]
FROZEN='692b0fa99a6774530a119c5d3be207e87f4090b2'
ROM='c5d443cf226155362ddb5c71faf1a9a590ef8e4ff3f2446bc75ad4acbe0450a4'
def source(d,out):
    compiler=PROJECT/'designs/gemma_decoder/compile_program.py'
    deps=['designs/gemma_decoder/compile_program.py','designs/gemma_decoder/rtl/gemma_decoder.v',
          'designs/gemma_attention_endpoint/rtl/gemma_attention_endpoint.sv','designs/gemma_tensor_move/rtl/tensor_layout.svh',
          'designs/gemma_decoder/tb/ffn4/ffn_system.cpp','designs/gemma_resident_head/rtl/gemma_ffn_pairs.sv','designs/gemma_resident_head/rtl/gemma_resident_head.sv',
          'designs/gemma_tensor_move/rtl/gemma_tensor_move.sv','designs/gemma_decoder/rtl/gemma_decoder_control.v']
    hashes={rel:digest(subprocess.check_output(['git','show',FROZEN+':'+rel],cwd=PROJECT)) for rel in deps}
    require(hashes[deps[0]]==digest(compiler.read_bytes()),'generator lineage')
    bench=subprocess.check_output(['git','show',FROZEN+':designs/gemma_decoder/tb/ffn4/ffn_system.cpp'],cwd=PROJECT).decode()
    require(bench.count(f'write(12,{EPOCH});')==1 and bench.count('write(4,1);result(true,false);')==1,'single begin epoch binding')
    tensor=d/'full-runtime/experiments/kv260-full-runtime/manifest.json'
    require(digest(tensor.read_bytes())=='3daa25c4dca39c8abff26636fba85396d2018e3b2a5a72d1e50192546d7e7756','source tensor manifest')
    subprocess.run([sys.executable,compiler,tensor,out/'deck','--context','2048','--exact-body','--exact-head','--exact-ffn'],check=True)
    native=d/'hp0-readline-r19-run/24-12/native'
    for n in ['deck.vh','deck.hex','deck.json']:require((native/n).read_bytes()==(out/'deck'/n).read_bytes(),'frozen ROM '+n)
    deck=json.loads((native/'deck.json').read_text());require(digest((native/'deck.hex').read_bytes())==ROM,'ROM digest')
    return deck,json.loads(tensor.read_text()),hashes

def resolve(deck,p,op):
    w=op['words'];code,labels,k,n,a,b,c,d,rd,wr=w;l=op['layer']
    def addr(x):return BASE[(x>>28)-1]+(x&0x0fffffff) if x else 0
    first_key=0 if l in (5,11,17) else max(0,p-511)
    return [p,op['id'],code,labels&255,labels>>8&255,k,n,addr(a),
            addr(b)+(1024*(p+(deck['rope_positions'] if labels>>16&1 else 0)) if code==8 else 0),
            addr(c),addr(d),rd+(1024*(p+1-first_key) if code==11 else 0),wr,first_key,p+1-first_key]

def compare(session_a,session_b,deck,positions,tokens,gather,paired,inventory=False):
    a={'values':{},'output':{},'retire':[]}
    for pos in positions:
        call=simulate(deck,[pos],tokens,gather,session=session_a)
        for k in ['values','output']:a[k].update(call[k])
        a['retire'].extend(call['retire'])
    b=simulate(deck,positions,tokens,gather,paired=paired,session=session_b,inventory=inventory)
    require(a['values']==b['values'] and a['output']==b['output'],'scratch/dataflow provenance mismatch')
    require(sorted(a['retire'])==sorted(b['retire']),'logical retire ordering/ledger')
    require(session_a.rows==session_b.rows and session_a.public==session_b.public and session_a.commits==session_b.commits,'architectural cache/results')
    return a,b

def ffn_dag(deck,pair,out):
    # Template is expanded by context and layer. Per-shard gates reflect the native endpoint.
    # The edge to GEGLU is row-local: it can run while the up DMA is returning other rows.
    phase=[
        ('activation','prior Q8 scratch producer and activation DMA completion'),
        ('gate','activation; four weight shard readers and 2048 ordered row scores'),
        ('up','activation; gate all four readers quiescent and row counters complete'),
        ('GEGLU[index]','gate[index] and up[index] available in this context; 32 ordered row pairs per block'),
        ('hidden_q8[0:64]','all 64 GEGLU blocks staged; up readers complete; lanes idle; ordered hidden load'),
        ('down','all hidden Q8 blocks loaded; four readers and 640 ordered score completions'),
        ('scratch_write','down readers and row counters complete; private 640 F32 destination'),
        ('retire','scratch_write accepted; successful B completion; tagged position/index/epoch; exact byte ledger'),
    ]
    with (out/'op17-dag.tsv').open('w') as f:
        w=csv.writer(f,delimiter='\t',lineterminator='\n');w.writerow(['position','pc','layer','stage','predecessors_and_completion'])
        for _,p,pc,op,_,_ in pair['retire']:
            if op==17:
                for name,edges in phase:w.writerow([p,pc,deck['ops'][pc]['layer'],name,edges])

def compact_tables(pair,out):
    instruction_time={identity:(i,k) for i,(k,nodes) in enumerate(pair['plan']) for identity in nodes}
    with (out/'pair-dag.tsv').open('w') as fp:
        w=csv.writer(fp,delimiter='\t',lineterminator='\n');w.writerow(['group','kind','position','pc','previous_pc','read_and_KV_fences'])
        for (p,pc),(i,k) in instruction_time.items():
            deps=sorted(pair['dependencies'][p,pc])
            require(all(instruction_time[d][0]<i for d in deps),'dependency violates DMA retirement fence')
            w.writerow([i,k,p,pc,pc-1 if pc>1 else '-',','.join(f'{a}/{b}' for a,b in deps) or '-'])
    lives=list(pair['lives'].values());ticks=[0]*(len(pair['plan'])+1)
    for z in lives:
        ticks[z['birth_group']]+=z['bytes'];ticks[z['last_read_group']+1]-=z['bytes']
    n=peak=0
    for v in ticks:n+=v;peak=max(peak,n)
    with (out/'pair-scratch-liveness.tsv').open('w') as fp:
        w=csv.DictWriter(fp,fieldnames=list(lives[0]),delimiter='\t',lineterminator='\n');w.writeheader();w.writerows(lives)
    return peak

def logic(deck,d,out):
    fixture=d/'ffn4-exact-run/sys-fixture'
    expected=(fixture/'expected.tsv').read_bytes()
    require(digest(expected)=='1af85cc6e04cf50eed06d50121afc1edfaf92a982e343a7523deebf9066c8441','expected descriptor binding')
    exp=[list(map(int,line.split())) for line in expected.splitlines()]
    resolved=[resolve(deck,p,op) for p in range(7) for op in deck['ops'] if p==0 or op['id']]
    require(resolved==exp,'resolved descriptor/reference mismatch')
    native_req=json.loads((fixture/'request.json').read_text());prompt=native_req['prompt_ids'];ids=native_req['expected_ids']
    tokens=dict(enumerate(prompt));gather={5,6};a=Session(EPOCH,0);b=Session(EPOCH,0)
    ledgers=[(0,0,1,0,0)];cases=[];peak=None
    for group in [[0,1],[2,3],[4,5],[6]]:
        if group==[6]:
            require(b.public[-1]==(5,'ok') and b.next==6,'head result not committed')
            tokens[6]=ids[0]
        serial,pair=compare(a,b,deck,group,tokens,gather,len(group)==2,inventory=group==[4,5])
        ledgers += [(p,pc,op,rd,wr) for _,p,pc,op,rd,wr in serial['retire']]
        if group==[4,5]:
            peak=compact_tables(pair,out);ffn_dag(deck,pair,out)
        cases.append({'positions':group,'logical_commands':len(serial['retire']),'dispatch_groups':len(pair['plan']),
                      'shared_weight_groups':pair['counts']['shared-weight'],'kv_rows_read':pair['kv_rows_read'],
                      'provenance_sha256':digest(repr(sorted(pair['values'].items())).encode())})
    trace=d/'hp0-readline-r19-run/24-12'
    require((trace/'system-revision').read_text().strip()==FROZEN and (trace/'full.code').read_text().strip()=='0','sequential reference source/exit')
    raw=(trace/'full.csv').read_bytes();lines=[x.split(',') for x in raw.decode().splitlines()]
    retire=[tuple(map(int,r[1:6])) for r in lines if r[0]=='retire']
    require(retire==ledgers and len(retire)==3801,'real trace logical retire/bytes')
    require([(int(r[1]),int(r[2])) for r in lines if r[0]=='ddr_token']==[(5,ids[0]),(6,ids[1])],'external ID/position')
    require([int(r[2]) for r in lines if r[0]=='token']==ids,'delivery order')
    require(''.join(native_req['pieces_hex'][str(i)] for i in ids)==native_req['expected_prefix_hex'],'delivered bytes')
    # Use both positions on either side of the wrap in a full-layer structural replay.
    boundaries={}
    for pos in (510,511,512):
        seq=Session(EPOCH,pos); candidate=Session(EPOCH,pos)
        _,p=compare(seq,candidate,deck,[pos,pos+1],{pos:2,pos+1:818},set(),True)
        boundaries[pos]=p['kv_rows_read']
    negative={}
    for label,kwargs,pos in [('scratch_alias',{'alias':True},0),('early_next_append',{'early':True},511),
                             ('future_key',{'future':True},510),('different_epoch_per_position',{'wrong_epoch':True},0)]:
        try:simulate(deck,[pos,pos+1],{pos:2,pos+1:818},set(),True,**kwargs)
        except Violation as e:negative[label]=str(e)
        else:raise Violation('negative escaped '+label)
    issued=(EPOCH,511,22,10,2048,1024)
    require(not accept_retire(issued,(EPOCH,512,*issued[2:]),True) and not accept_retire(issued,issued,False),'bad tagged/DMA completion accepted')
    for ix,name in enumerate(['epoch','position','descriptor_index']):
        bad=list(issued);bad[ix]+=1
        require(not accept_retire(issued,tuple(bad),True),'stale tag advanced')
        negative['stale_'+name]='ignored without PC advance'
    negative['pending_DMA']='held until quiescent'
    for label,positions,tokens in [('context_overflow',[2047,2048],{2047:2,2048:818}),('unknown_next_input',[0,1],{0:2}),('bad_token_id',[0],{0:262144})]:
        try:simulate(deck,positions,tokens,set(),True)
        except Violation as e:negative[label]=str(e)
        else:raise Violation('bad argument escaped '+label)
    try:accept_retire(issued,(*issued[:-1],1008),True)
    except Violation:negative['bad_DMA_byte_count']='rejected'
    else:raise Violation('short DMA ledger escaped')
    order=Session(EPOCH,0)
    try:order.publish(1,EPOCH,{})
    except Violation as e:negative['reordered_public_result']=str(e)
    else:raise Violation('out-of-order public result escaped')
    for fail in (0,1):
        ss=Session(EPOCH,0); simulate(deck,[0,1],{0:2,1:818},set(),True,session=ss,fail=fail,abort_pc=24)
        ref=Session(EPOCH,0)
        if fail:simulate(deck,[0],{0:2},set(),session=ref)
        require(ss.rows==ref.rows and ss.next==fail and not ss.valid and ss.public[-1]==(fail,'endpoint_fault'),'uncommitted KV leaked on fault')
    # One-token prompt and odd prompt tail remain full owner-private scalar calls, including gather.
    one=simulate(deck,[0],{0:2},{0},True);require(one['counts']['shared-weight']==0 and len(one['retire'])==545,'single-token prompt')
    tail=simulate(deck,[2],{2:5279},{2},True);require(tail['retire']==simulate(deck,[2],{2:5279},{2})['retire'],'odd tail fallback')
    return {'logical_reference_retire_records':len(retire),'resolved_reference_rows':len(exp),'serial_full_csv_sha256':digest(raw),
        'groups':cases,'boundary_rows_read_all_layers':boundaries,'peak_live_value_bytes_conservative':peak,
        'scratch_bytes_per_position':90112,'private_KV_bytes_two_positions':2*18*1024,'single_begin_epoch':EPOCH,
        'output_ids':ids,'delivered_hex':native_req['expected_prefix_hex'],'ordered_public_results':b.public,
        'negative':negative,'fault_publication_prefixes_checked':[0,1],'short_tail_and_decode':'scalar ROM',
        'qualification':'transaction-level retire events, symbolic scratch/KV version equivalence; numerical cuts tested separately'}

def main():
    p=argparse.ArgumentParser();p.add_argument('campaign',type=Path);p.add_argument('build',type=Path)
    args=p.parse_args();d=args.campaign.resolve();out=args.build.resolve();out.mkdir()
    deck,manifest,sources=source(d,out)
    report=logic(deck,d,out)
    model=compile_reference(d.parent/'kv260-max-campaign/full-npu',out)
    report.update(rom=ROM,source_revision=FROZEN,source_files=sources,short_native=read_cuts(d,manifest,model),long_native=boundary(d,model))
    (out/'receipt.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    print('PASS',len(deck['ops']),'ROM rows;',report['logical_reference_retire_records'],'sequential retirements;',
          report['short_native']['fp32_words_equal'],'native projection words;',report['long_native']['all_layer_boundary_mask_rows'],'native masks')
if __name__=='__main__':main()
