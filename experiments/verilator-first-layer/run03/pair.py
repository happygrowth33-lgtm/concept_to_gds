"""Run matched run03 full-geometry LM and native first-layer diagnostics on archived RTL."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import sys
from probe import generate
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from replay import FAST,ARCHIVE,check,sha,stats,write
BASES={'scalar':'ff3b93da8cfc3d864048d6822f1599cbeca40ce56c96002b662f7a4676478842',
       'tier1':'4757043d55c1273f74995bf0bf627fe8116c2b64565a72e30ffa0d861a185206'}
ROW=struct.Struct('<III')
BEAT=struct.Struct('<II16s')


def prepare(args):
    out=args.build
    out.mkdir()
    orig=args.run03/'short2-fixture'
    fixture=out/'fixture';fixture.mkdir()
    for p in orig.iterdir():
        if p.name!='expected.tsv':
            (fixture/p.name).symlink_to(p.resolve())
    raw=[list(map(int,s.split())) for s in (orig/'expected.tsv').read_text().splitlines()]
    rows=[r for r in raw if r[0]==0 and r[1]<=32]
    lm=next(r.copy() for r in raw if r[0]==5 and r[1]==545)
    lm[0],lm[1],lm[-1]=0,33,1
    check(lm[7]==rows[29][10] and rows[29][11:13]==[2560,688],'PC29 query origin')
    (fixture/'expected.tsv').write_text(''.join(' '.join(map(str,r))+'\n' for r in [*rows,lm]))
    g=args.n4/'layer01/run'
    check(sha(g/'writes.bin')==json.loads((HERE.parent/'oracle.json').read_text())['writes.bin'],'native ledger')
    raw=(g/'writes.bin').read_bytes();offset=0
    for pc in range(33):
        pos,idx,n=ROW.unpack_from(raw,offset);offset+=ROW.size
        payload=raw[offset:offset+n*BEAT.size];offset+=len(payload)
        if pc==29:
            expected=b''.join(b for _,_,b in BEAT.iter_unpack(payload))
            check(len(expected)==688,'padded query')
            (out/'query.bin').write_bytes(expected)
    check(sha(args.weights)=='f04e39f80b7a3c7a79a1d49782d7d271a0a625758f6d18693fa742fa6906701b','head weights')
    oracle=args.oracle/'oracle.h'
    check(sha(oracle)=='337f7922a34174282202b053b69db7ca096fde5a32f2f0588470c4d7c5bf4531','row scorer')
    subprocess.run(['c++','-O2','-std=c++17','-ffp-contract=off','-I'+str(args.oracle),HERE/'golden.cpp','-o',out/'golden'],check=True)
    summary=subprocess.check_output([out/'golden',args.weights,out/'query.bin',out/'scores.bin'],text=True).split()
    write(out/'gold.json',dict(winner=int(summary[0]),bits=int(summary[1]),query_sha256=sha(out/'query.bin'),
                               all_score_words_sha256=sha(out/'scores.bin')))


def run(arm,args):
    out=args.build/arm;out.mkdir(exist_ok=args.reuse_hot)
    stage=(args.run03/arm).resolve();obj=stage/'obj'
    for name,h in json.loads((HERE/'inputs.json').read_text())[arm].items():
        check(sha(stage/name)==h,'changed generated input '+name)
    check(sha(obj/ARCHIVE)==BASES[arm],'model archive')
    check(sha(stage/'ffn_system.cpp')=='17b2a392166992434e8d78107330487327ffa2e55283ff226924d8f67907c51a','original harness')
    binary=json.loads((stage/'binary.json').read_text())
    check(sha(obj/'Vobserved_decoder')==binary['binary_sha256'],'binary pin')
    h=args.n4/'axi_memory.hpp'
    check(sha(h)=='3023b42ce52fd3cc4730536bca17b2440e5d5ddb8c75e6f4b75929dc0caa2fbc','sparse DDR')
    shutil.copyfile(h,out/h.name)
    (out/'driver.cpp').write_text(generate(arm,stage))
    rom=out/'memory';rom.mkdir(exist_ok=args.reuse_hot)
    for p in (stage/'stage/memory').iterdir():
        if p.name!='deck.hex' and not (rom/p.name).exists():(rom/p.name).symlink_to(p)
    d=(stage/'stage/memory/deck.hex').read_text().splitlines()
    check(len(d)==546 and int(d[545][-2:],16)==14 and int(d[33][-2:],16)==4,'real ROM shape')
    d[33]=d[545];(rom/'deck.hex').write_text('\n'.join(d)+'\n')
    if not (rom/'scores.bin').exists():(rom/'scores.bin').symlink_to(args.build/'scores.bin')
    log=(stage/'compile.log').read_text().splitlines()
    cmds=[shlex.split(l) for l in log if l.startswith('c++ ')]
    cc=next(c.copy() for c in cmds if '-c' in c and c[-2]=='ffn_system.o')
    cc[-1]=str(out/'driver.cpp');cc[cc.index('-o')+1]=str(out/'driver.o')
    cc[1:1]=['-MF',str(out/'driver.d'),'-I'+str(HERE),'-Wno-deprecated-declarations']
    with (out/'shim.log').open('w') as f:
        subprocess.run(cc,cwd=obj,stdout=f,stderr=f,check=True)
    link=next(c.copy() for c in cmds if c[-1]=='Vobserved_decoder')
    link[link.index('ffn_system.o')]=str(out/'driver.o')
    original=link.copy();original[-1]=str(out/'diag-o2')
    subprocess.run(original,cwd=obj,check=True)
    hot=next(c.copy() for c in cmds if c[-2]==FAST)
    check([t for t in hot if t.startswith('-O')]==['-Os','-O2'],'O2 hot flags')
    hot[hot.index('-O2')]='-O1';hot[hot.index('-o')+1]=str(out/FAST);hot[1:1]=['-MF',str(out/'hot.d')]
    if args.reuse_hot:
        pinned=json.loads((out/'hot-pins.json').read_text())
        check(pinned==dict(base=BASES[arm],hot=sha(out/FAST),archive=sha(out/ARCHIVE)),'reused hot object')
    else:
        with (out/'compile.time').open('w') as f:
            subprocess.run(['/usr/bin/time','-l',*hot],cwd=obj,stderr=f,check=True)
        shutil.copyfile(obj/ARCHIVE,out/ARCHIVE)
        subprocess.run(['ar','r',ARCHIVE,FAST],cwd=out,check=True)
        write(out/'hot-pins.json',dict(base=BASES[arm],hot=sha(out/FAST),archive=sha(out/ARCHIVE)))
    members=lambda a:subprocess.check_output(['ar','t',a],text=True).splitlines()
    check(members(out/ARCHIVE)==members(obj/ARCHIVE),'archive membership')
    for n in members(out/ARCHIVE):
        if not n.startswith('__.SYMDEF'):
            get=lambda a:subprocess.check_output(['ar','p',a,n])
            check((get(out/ARCHIVE)!=get(obj/ARCHIVE))==(n==FAST),'changed member '+n)
    link[link.index(ARCHIVE)]=str(out/ARCHIVE);link[-1]=str(out/'diag-o1')
    subprocess.run(link,cwd=obj,check=True)
    link[link.index(str(out/'driver.o'))]='ffn_system.o';link[-1]=str(out/'full-diagnostic-o1')
    subprocess.run(link,cwd=obj,check=True)
    receipt=dict(arm=arm,base_archive=BASES[arm],candidate_archive=sha(out/ARCHIVE),
                 inputs=json.loads((args.build/'gold.json').read_text()),diagnostic_rom=sha(rom/'deck.hex'),
                 driver_source=sha(out/'driver.cpp'),original_hot_bytes=(obj/FAST).stat().st_size,
                 candidate_hot_bytes=(out/FAST).stat().st_size,full_candidate_sha256=sha(out/'full-diagnostic-o1'),
                 compile=stats(out/'compile.time'),runs=[])
    prior=None
    for mode in ('O2','O1'):
        case=out/mode;case.mkdir()
        cmd=['/usr/bin/time','-l',out/('diag-'+mode.lower()),args.build/'fixture','normal','8000000','striped',case,'192','96']
        with (case/'full.csv').open('w') as f,(case/'time.log').open('w') as e:
            subprocess.run(cmd,cwd=rom,stdout=f,stderr=e,check=True,timeout=900)
        lines=(case/'full.csv').read_text().splitlines()
        raw,score,cycle,witness=next(row.split(',')[1:] for row in lines if row.startswith('L2HEAD,'))
        check([int(raw),int(score)]==[receipt['inputs']['winner'],receipt['inputs']['bits']],'independent LM winner/score')
        body,done=[row.split(',') for row in lines if row.startswith('L2TIME,')]
        body_record=next(row for row in lines if row.startswith('retire,0,33,14,'))
        physical=[int(i) for i in body_record.split(',')[4:]]
        native_gold=args.n4/'layer01/run'
        fixed=(native_gold/'writes.bin').read_bytes();actual=(case/'writes.bin').read_bytes()
        check(actual.startswith(fixed),'body write bytes with original address/strobe and positions')
        target,strobe,data=BEAT.unpack_from(actual,len(fixed)+ROW.size)
        check(ROW.unpack_from(actual,len(fixed))==(0,33,1) and len(actual)==len(fixed)+ROW.size+BEAT.size and
              target==536956928 and strobe==15 and int.from_bytes(data[:4],'little')==int(raw),'complete head write')
        run=dict(mode=mode,score=int(score),token=int(raw),end_cycle=int(cycle),axi_handshakes_sha256=witness,
                 body_cycle=int(body[2]),body_wall_s=float(body[3]),body_cpu_s=float(body[4]),
                 head_wall_s=round(float(done[3])-float(body[3]),6),head_cpu_s=round(float(done[4])-float(body[4]),6),
                 all_writes_sha256=sha(case/'writes.bin'),head_descriptor=physical,**stats(case/'time.log'))
        hashes={n:sha(case/n) for n in ('writes.bin','axi.csv','logical.csv','ffn-in.bin','ffn-out.bin','decode-local.csv','position-timing.csv')}
        hashes['timing_free_console']=hashlib.sha256('\n'.join(l for l in lines if not l.startswith('L2TIME,')).encode()).hexdigest()
        check(prior is None or prior==hashes,'AXI/scores/bytes/edge drift')
        prior=hashes;receipt['runs'].append(run);receipt['trace_digests']=hashes
        write(out/'result.json',receipt)
        print(arm,mode,run,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['prepare','scalar','tier1']);p.add_argument('--reuse-hot',action='store_true')
    for name in ('run03','n4','oracle','weights','build'):p.add_argument(name,type=Path)
    args=p.parse_args()
    for key in ('run03','n4','oracle','weights','build'):setattr(args,key,getattr(args,key).resolve())
    os.setpriority(os.PRIO_PROCESS,0,20)
    if args.action=='prepare':prepare(args)
    else:run(args.action,args)
