"""Recompute physical CPU-only short-prompt rates and sampled process-lifetime waiting."""
import argparse
import json
from pathlib import Path
from check import check_reference,read_rows,validate_tokens
from check_cpu import check

def verify(path):
    report={}
    ref=check_reference()
    for r in read_rows(path):
        team=int(r['pool'].split('-')[1])
        check(r['decode_threads']==team and r['batch_threads']==team,'team mismatch')
        first,last={},{}
        for _, sample in r['task_samples']:
            for tid,_,_,cpu,wait,_ in sample:
                first.setdefault(tid,(cpu,wait))
                last[tid]=(cpu,wait)
        cpu_s,wait_s=[sum(last[k][j]-v[j] for k,v in first.items())/1e9 for j in (0,1)]
        elapsed=rate=None
        if r['completed']:
            out=r['output']|{'prompt':'short','arm':'cpu','round':0}
            validate_tokens(out,ref,team)
            elapsed=out['elapsed_s']
            rate=16/elapsed
        report[r['pool']]={'matched_worker_count':team,'completed':r['completed'],'app_s':elapsed,
                            'delivered_output_tok_s':rate,'process_s':r['process_s'],
                            'sum_sampled_thread_cpu_s':cpu_s,'sum_sampled_thread_runnable_wait_s':wait_s}
    check(set(report)=={'default-4','pinned-1','pinned-2','pinned-3','pinned-4'},'incomplete campaign')
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('samples',type=Path)
    print(json.dumps(verify(parser.parse_args().samples),indent=2))
