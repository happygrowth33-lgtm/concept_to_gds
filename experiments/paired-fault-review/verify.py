"""Verify released evidence, queue witnesses, and optional git bindings without rebuilding."""
import argparse
import csv
import hashlib
import json
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parent
REV={'pre':'fa3ae90de66a256cd6f91bc8ce305a5498cf5ce7','post':'4534987ad578ca9f0c6930bd65a8898b5a5918aa'}
def require(value,reason):
    if not value:raise ValueError(reason)
def read_table(path,dialect):
    with path.open() as f:return list(csv.DictReader(f,delimiter=dialect))
def digest(raw):return hashlib.sha256(raw).hexdigest()
def manifest(file):
    return {name:h for h,name in (l.split('  ',1) for l in file.read_text().splitlines())}
def check(root,git):
    summary={}
    for tag in ['original','final']:
        variants={}
        for variant,rev in REV.items():
            folder=root/tag/variant
            hashes=manifest(folder/'inputs.sha256')
            if git:
                for path,h in hashes.items():
                    require(digest(subprocess.check_output(['git','-C',str(git),'show',rev+':'+path]))==h,path)
            rows=read_table(folder/'cases.csv',',')
            events=read_table(folder/'events.tsv','\t')
            table={r['case']:r for r in rows}
            require(len(table)==32 and len(rows)==32,'missing or duplicate cases')
            require(all(int(r['cycle'])>=4 for r in events),'event ordering')
            require(sum(r['event']=='cmd' for r in events)==len(table),'command handshakes')
            passes=sum(r['pass']=='1' for r in rows)
            code=int((folder/'exit.code').read_text())
            require(code==int(passes!=len(rows)),'process exit')
            require(all(r['pass']=='1' for r in rows if r['case'].startswith('legal')),'legal controls')
            for name in ['multi_R_natural','multi_R_indefinite_lane_backpressure','multi_R_pending_AR']:
                case=table[name];ev=[e for e in events if e['case']==name]
                peer=[e for e in ev if e['event']=='outstanding_at_SLVERR' and e['port_or_position']!='0']
                require(sum(int(e['length_or_status']) for e in peer)==int(case['other_outstanding_beats']),'queue witness')
                require(len(peer)==int(case['other_outstanding_bursts'])>=4,'multiple peer bursts')
                require(int(case['delayed_peer_rlast'])>=int(case['rerr_cycle'])+230,'held peer RLAST')
                require(sum(e['event']=='post_fault_AR' for e in ev)==int(case['post_fault_ar']),'AR witness')
                if name.endswith('pending_AR'):
                    require(any(e['event']=='AR_held_through_cancel' for e in ev),'stalled AR preservation')
            clamp=table['multi_R_indefinite_lane_backpressure']
            if variant=='pre':
                require(int(clamp['retire'])<0 and int(clamp['cycles'])==55000,'bounded counterexample')
                require(int(table['multi_R_natural']['post_fault_ar'])>400,'new post-error work')
                for name,expected in [('B0_final_SLVERR',1),('B1_final_SLVERR',3)]:
                    require(int(table[name]['success_mask'])==expected,'pre-fix writer observation')
            else:
                for name,s,f in [('B0_final_SLVERR',0,3),('B1_final_SLVERR',1,2)]:
                    row=table[name]; require(int(row['success_mask'])==int(row['actual_success'])==s and int(row['fault_mask'])==f,'B fault/success')
                    require(int(row['retire'])>max(int(row['b0_final']),int(row['b1_final'])),'retired before B')
                negatives=[r for r in rows if not r['case'].startswith(('legal','B0','B1','multi_R'))]
                require(len(negatives)==20 and all(all(int(r[f])==0 for f in ['ar','r','aw','w','b']) and int(r['fault_mask'])==3 for r in negatives),'fast rejection')
                if tag=='original':
                    require(passes==31 and clamp['first_failure']=='no blocked lane witness' and int(clamp['clamped_lane_stalls'])==4,'initial non-vacuity outcome')
                else:
                    require(passes==32 and int(clamp['pre_err_buffered_blocked'])>=36 and int(clamp['post_err_compute_offers_while_clamped'])==0,'final ready/offer coverage')
            variants[variant]={'hashes':hashes,'table':table}
            summary[tag+'_'+variant]={'passed':passes,'cases':len(rows),'exit':code}
        keys=variants['pre']['hashes'].keys()
        require(keys==variants['post']['hashes'].keys(),'source list changed')
        changed=sorted(k for k in keys if variants['pre']['hashes'][k]!=variants['post']['hashes'][k])
        require(changed==['designs/gemma_decoder/rtl/gemma_paired_head.sv','designs/kv260_live_prefill/rtl/kv_hp_reader.v'],'unexpected source delta')
        for name,r in variants['post']['table'].items():
            if name.startswith('legal'):require(r==variants['pre']['table'][name],'legal control mismatch '+name)
    return summary
if __name__=='__main__':
    cli=argparse.ArgumentParser();cli.add_argument('--git',type=Path);cli.add_argument('--evidence',type=Path,default=ROOT/'evidence')
    args=cli.parse_args(); bindings=args.evidence/'SHA256SUMS'
    for name,h in manifest(bindings).items():require(digest((ROOT/name).read_bytes())==h,'checksum '+name)
    print(json.dumps(check(args.evidence,args.git),indent=2))
