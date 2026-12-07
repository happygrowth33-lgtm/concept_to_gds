"""Verify dual-driver quiescence and starter restoration from a copied board transcript."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

def check(text):
    lines=text.replace('\r','').splitlines()
    def unique(pattern):
        hits=[(n,m) for n,line in enumerate(lines) if (m:=re.fullmatch(pattern,line.strip()))]
        if len(hits)!=1:
            raise ValueError(f'expected one {pattern!r}, found {len(hits)}')
        return hits[0]
    switched,_ = unique(r'\[combo\] Switching from k26-starter-kits to kv260-head-prefill')
    began,b = unique(r'\[combo\] Starting rollback after workload/deployment exit ([0-9]+)')
    ended,e = unique(r'\[combo\] Restored k26-starter-kits\.bit\.bin, benchmark/deployment exit=([0-9]+)')
    if b[1]!=e[1] or not switched<began<ended:
        raise ValueError('misordered restoration or inconsistent exit code')
    idle={}
    for module in ('khh','pfl1'):
        header=f'[combo] Checking exclusive {module} open, PL clock, and DMA idle'
        seen=[n for n in range(began+1,ended) if lines[n].strip()==header]
        if len(seen)!=1:
            raise ValueError(f'missing or ambiguous restore-side {module} check')
        matches=[]
        for s in lines[seen[0]+1:ended]:
            if s.startswith('[combo]'): break
            if s.strip().startswith('{'):
                j=json.loads(s.strip())
                if all(k in j for k in ('quiescent','pending','status','pl0_ref_hz')):
                    matches.append(j)
        if len(matches)!=1:
            raise ValueError(f'missing or ambiguous {module} snapshot')
        info=matches[0]
        if info['quiescent']!=1 or info['pending']!=0 or info['status']&1 or info['pl0_ref_hz']<=0:
            raise ValueError(f'{module} did not report a clocked and idle device')
        if module=='pfl1' and info.get('device_id')!=0x50464c31:
            raise ValueError('wrong PFL1 ID')
        idle[module]=info
    return dict(status='verified',workload_exit=int(b[1]),restored='k26-starter-kits.bit.bin',quiescence=idle)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('transcript',type=Path)
    p.add_argument('--out',type=Path)
    p.add_argument('--rollback',type=Path,help='Separate private rollback log when the main transcript lacks its mirror.')
    args=p.parse_args()
    data=args.transcript.read_bytes()
    try:
        text=data.decode('utf-8','replace')
        if args.rollback:
            marker='[combo] Starting rollback after workload/deployment exit '
            text=text.split(marker,1)[0]+'\n'+args.rollback.read_text()
        result=check(text)
    except ValueError as error:
        print(f'rejected: {error}',file=sys.stderr)
        sys.exit(1)
    result['transcript_sha256']=hashlib.sha256(data).hexdigest()
    result['filename']=args.transcript.name
    if args.rollback:
        result['rollback_sha256']=hashlib.sha256(args.rollback.read_bytes()).hexdigest()
    encoded=json.dumps(result,indent=2)+'\n'
    if args.out:
        args.out.write_text(encoded)
    print(encoded,end='')
