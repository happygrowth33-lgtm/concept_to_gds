"""Two complete B1 sweeps on the fixed GGUF, with an independent Python score oracle."""
import argparse, ctypes as c, hashlib, json, mmap, os, struct, subprocess, sys
from pathlib import Path
here=Path(__file__).resolve().parent.parent
full=here.parents[1]
sys.path.insert(0,str(full/'split/tests'))
from replay import oracle

def child(args):
    doc=json.loads((full/'manifest.json').read_text())
    tensors={t['name']:t for t in doc['tensors']}
    index=json.loads((args.trace/'short.index.json').read_text())
    jobs=[j for j in index['jobs'] if j['phase']=='decode' and j['weight_segment']=='projections']
    assert len(jobs)==126 and all(j['batch']==1 for j in jobs)
    raw=(args.trace/'short.proj.bin').read_bytes()
    lib=c.CDLL(str(args.dso),use_errno=True)
    submit=lib.fc_submit_body4
    submit.argtypes=[c.c_char_p,c.c_void_p,c.c_void_p,c.c_uint,c.c_uint,c.c_uint,c.c_void_p,c.c_void_p]
    if args.case=='mandatory_missing':
        assert lib.fc_prj4_prepare()<0 and not lib.qa_commands() and not lib.qa_reads()
        print(json.dumps(dict(case=args.case,pass_=True)));return
    assert lib.fc_prj4_prepare()==0,(args.case,c.get_errno())
    aggregate=hashlib.sha256();checks=0;tr=c.create_string_buffer(raw)
    with args.model.open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_COPY) as model:
        base=c.addressof(c.c_uint8.from_buffer(model))
        for iteration in range(2):
            for j in jobs:
                t=tensors[j['tensor']];R=j['rows'];L=j['K']//32;step=34*L
                off=t['source_offset'];ofs=j['input_offset']
                scores=(c.c_int64*R)();scores[0]=123
                stats=c.create_string_buffer(64)
                # Hybrid's legacy placeholder and explicit standalone caller names
                # must resolve to the same fixed tensor, including repeated shapes.
                name=b'join_next_FC_DMA' if iteration==0 else t['name'].encode()
                inp=[name,base+off,c.addressof(tr)+ofs,L,R,1,scores,stats]
                if args.case in ('receipt_corrupt','regression','lost_counter','optional_missing'):
                    assert submit(*inp)==0
                    fault={'receipt_corrupt':6,'regression':7,'lost_counter':8,'optional_missing':0}[args.case]
                    lib.qa_fault(fault)
                    assert (lib.fc_prj4_finish()==0)==(not fault)
                    print(json.dumps(dict(case=args.case,pass_=True)));return
                if args.case!='good':
                    if args.case=='name':inp[0]=b'blk.9.unknown'
                    elif args.case=='bad_weight':
                        wrong=c.create_string_buffer(step*R);inp[1]=c.addressof(wrong)
                    else:lib.qa_fault(int(args.case))
                    assert submit(*inp)<0 and scores[0]==123 and not any(stats.raw),(args.case,c.get_errno())
                    assert lib.qa_reads()==(1 if args.case=='3' else 0),args.case
                    assert submit(*inp)<0 and lib.qa_reads()==(1 if args.case=='3' else 0)
                    print(json.dumps(dict(case=args.case,pass_=True,physical=False)))
                    return
                assert submit(*inp)==0,(name,c.get_errno())
                flags,cycles,inbytes,outbytes,resps=struct.unpack_from('<5I',stats)
                assert not flags and cycles>0 and outbytes==8*R and resps>0
                assert inbytes==4*((step+15)&~15)+R*step
                for r in (0,R//2,R-1):
                    assert scores[r]==oracle(model[off+r*step:off+(r+1)*step],raw[ofs:ofs+step],L),(j['tensor'],r)
                    checks+=1
                aggregate.update(bytes(scores))
    assert lib.qa_commands()==252 and lib.qa_reads()==252
    assert lib.fc_prj4_finish()==0 and lib.fc_prj4_finish()==0
    queries=lib.qa_queries()
    assert queries==3+(252 if os.environ["FC_PRJ4_PROBE_EACH"]=="1" else 0)
    print(json.dumps(dict(counter_ioctl_count=queries,commands=252,python_integer_checks=checks,all_q40_sha256=aggregate.hexdigest(),physical=False)))

def main(args):
    evidence=here/'evidence/v2'
    def run(mode,case,each='0'):
        env=dict(os.environ,FC_PRJ4_WEIGHTS=mode,FC_PRJ4_MODEL=str(args.model),FC_PRJ4_SPIN_US='0',FC_PRJ4_REQUIRE_COPY_TOTAL='1',FC_PRJ4_PROBE_EACH=each)
        if case in ('mandatory_missing','optional_missing'):env['MOCK_MISSING_COPY']='1'
        if case=='optional_missing':env['FC_PRJ4_REQUIRE_COPY_TOTAL']='0'
        cmd=[sys.executable,__file__,str(args.model),str(args.trace),str(args.dso),'--case',case]
        p=subprocess.run(cmd,env=env,capture_output=True,text=True)
        if p.returncode:raise RuntimeError((mode,case,p.stderr[-1000:]))
        return json.loads(p.stdout),p.stderr.splitlines()
    records={}
    for key in ('per_call','resident','per_call-probed','resident-probed'):
        mode=key.split('-')[0];probed='-' in key
        res,lines=run(mode,'good',str(int(probed)))
        def parse(tag):return [dict(kv.split('=',1) for kv in l.split()[1:]) for l in lines if l.startswith(tag+' ')]
        stage,=parse('FC_PRJ4_STAGE');jobs=parse('FC_BODY4');ports=parse('FC_BODY4_CHILD')
        assert len(jobs)==252 and len(ports)==1008
        assert all(int(j['mask'])==15 for j in jobs)
        assert int(stage['slots'])==(126 if mode=='resident' else 0) and int(stage['cold_ns'])>0
        weight=sum(int(j['host_weight_bytes']) for j in jobs)
        assert weight==(0 if mode=='resident' else 2*106536960)
        assert int(jobs[-1]['resident_runs'])==(252 if mode=='resident' else 0)
        assert all(int(j['warm_weight_user_bytes'])==0 for j in jobs)
        final,=parse('FC_PRJ4_COPY_FINAL');opening,=parse('FC_PRJ4_COPY_PREPARED')
        assert final['source']=='kernel_ioctl' and final['valid']=='1' and int(final['commands'])==252
        assert int(final['initial_total'])==321 and int(final['prepared_total'])-321==int(stage['host_weight_bytes'])
        assert int(final['final_total'])-int(final['prepared_total'])==weight==int(final['command_weight_user_bytes'])
        assert opening['initial_total']==final['initial_total'] and opening['prepared_total']==final['prepared_total']
        observed=parse('FC_PRJ4_COPY_CMD')
        assert len(observed)==(252 if probed else 0)
        for j,snap in zip(jobs,observed):
            assert snap['source']=='kernel_ioctl' and snap['valid']=='1' and snap['seq']==j['seq']
            assert int(snap['after_total'])-int(snap['before_total'])==int(j['host_weight_bytes'])
        log=evidence/(key+'.log');log.write_text('\n'.join(lines)+'\n')
        records[key]=dict(**res,ports=len(ports),stage=stage,final=final,command_weight_user_bytes=int(final['command_weight_user_bytes']),
            command_activation_user_bytes=sum(int(j['host_activation_bytes']) for j in jobs),
            per_leaf_weight_reads=sum(int(x['weight_read']) for x in ports))
    assert records['resident']['all_q40_sha256']==records['per_call']['all_q40_sha256']
    records['negative']=[]
    for case in ['name','bad_weight','1','2','3','4','5','9','mandatory_missing','optional_missing','receipt_corrupt','regression','lost_counter']:
        result,lines=run('per_call' if case=='9' else 'resident',case)
        receipts=[dict(kv.split('=',1) for kv in l.split()[1:]) for l in lines if l.startswith('FC_PRJ4_COPY_FINAL ')]
        if case=='mandatory_missing':assert not receipts
        else:
            rec,=receipts
            assert rec['valid']=='0'
            if case=='9':assert rec['command_weight_user_bytes']=='17' and rec['commands']=='0'
            if case=='optional_missing':assert rec['source']=='unavailable' and 'command_weight_user_bytes' not in rec
            if case in ('lost_counter','regression'):assert 'command_weight_user_bytes' not in rec
            result['receipt']=rec
        records['negative'].append(result)
    (evidence/'host-qa.json').write_text(json.dumps(records,indent=2)+'\n')
    print(json.dumps(records,indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for a in ('model','trace','dso'):p.add_argument(a,type=lambda x:Path(x).resolve())
    p.add_argument('--case');a=p.parse_args();(child if a.case else main)(a)
