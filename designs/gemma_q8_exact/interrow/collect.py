#!/usr/bin/env python3
"""Collect bounded replay counters. Refuse incomplete lanes, missing controls or changed traffic."""
import argparse
import csv
import json
from pathlib import Path
from n4 import compare


def collect(build, dest):
    dest.mkdir(exist_ok=True)
    streams = []
    raw = []
    rates = {(1, 1), (15, 16), (15, 32)}
    cases = {'lm', 'upper', 'q', 'attn_output', 'gate', 'up', 'down'}
    for implementation in ('base', 'overlap'):
        rows = list(csv.reader((build/'lane-final'/f'{implementation}.log').read_text().splitlines()))
        assert rows[-1] == ['PASS']
        assert [r[1:3] for r in rows if r[0]=='RAW'] == [['0','16'],['1','16']]
        raw.extend([[implementation, *r[1:]] for r in rows if r[0]=='RAW'])
        observed = set()
        for kind,*values in rows:
            if kind!='STREAM':
                continue
            name=values[0]
            p,q,f,n,elapsed,count,command,beats,stall,backpressure,blocks=map(int,values[1:])
            assert n==256 and count==240
            row_blocks={'down':64,'attn_output':32}.get(name,20)
            assert blocks==n*row_blocks
            assert beats==(row_blocks*34+15)//16 + n*row_blocks*(18 if name=='upper' else 34)//16
            observed.add((name,p,q,f))
            streams.append([implementation,name,p,q,f,n,elapsed,count,command,beats,stall,backpressure,blocks])
        assert observed=={(name,p,q,0) for name in cases for p,q in rates}|{('upper',15,16,1)}
    columns=('implementation case pace_numerator pace_denominator injected_fault rows warm_cycles warm_intervals '
             'first_weight_to_final_score_cycles accepted_total_beats weight_beat_wait_cycles '
             'block_valid_not_ready_cycles accepted_blocks')
    for filename,header,rows in [('stream.csv',columns,streams),('direct.csv','implementation reset_midstream completed_rows cycles',raw)]:
        with (dest/filename).open('w') as f:
            writer=csv.writer(f,lineterminator='\n');writer.writerow(header.split());writer.writerows(rows)
    n4=json.loads((build/'n4/results.json').read_text())
    assert len(n4)==16
    compare(n4)
    sched=json.loads((build/'scheduler-final/paired.json').read_text())
    for tag in sched:
        assert sched[tag]['native_outputs']=='pass' and sched[tag]['token']==3549
        assert sched[tag]['witness_sha256']=='1c901c72902b65377693c0f0bc9e26f507943f24e1e0dfae7c811ac8e0752fc2'
    area=json.loads((build/'area/area.json').read_text())
    for name in ('good','legacy','early','unreserved'):
        log=(build/'proof-complete'/f'{name}.log').read_text()
        assert ('Induction step proven: SUCCESS!' if name in {'good','legacy'} else 'proof did fail') in log
    for filename,data in [('n4.json',n4),('scheduler.json',sched),('area.json',area)]:
        (dest/filename).write_text(json.dumps(data,indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('build',type=Path);p.add_argument('dest',type=Path)
    a=p.parse_args();collect(a.build,a.dest)
