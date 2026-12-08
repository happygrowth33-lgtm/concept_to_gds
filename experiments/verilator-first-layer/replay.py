"""Recompile one frozen Verilator generated unit and replay the exact PC32 native oracle."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import statistics
import struct
import subprocess

FAST = 'Vobserved_decoder_vm_classes_0.o'
ARCHIVE = 'Vobserved_decoder__ALL.a'
PINS = {
    'obj/'+ARCHIVE: '10d4b9ecdf6ab7e3cfffe1068e2e8df49881f130fa0037ef990e81c6c59a9127',
    'obj/'+FAST: 'e394e96c9ae9262078a2dcbd81cee713fdcdc1a9cc21948e70a385a410a81f7d',
    'layer01/bench.o': '7c5b0b25541de53e811b33043c6a715784ee184e0ab0fc4bd6173c06131d90ee',
    'layer01/layer_probe': '12ac0e3ccb4b1fc0d307ccd1d724902f0393edf2a98d0f5c87305aff18591e95',
    'layer01/run/result.json': '41f95e8df1aedfe047ea094f8715bdde21b40723879b5dd4bff73966c7f8595e',
}
ARTIFACTS = ('writes.bin','full.csv','logical.csv','axi.csv','position-timing.csv',
             'decode-local.csv','ffn-in.bin','ffn-out.bin')
HERE = Path(__file__).resolve().parent


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def check(ok, why):
    if not ok:
        raise ValueError(why)


def stats(path):
    log=path.read_text()
    m=re.search(r'([\d.]+) real\s+([\d.]+) user\s+([\d.]+) sys',log)
    wall,user,system=map(float,m.groups())
    result=dict(wall_s=wall,cpu_s=round(user+system,2),user_s=user,system_s=system)
    for key,label in [('instructions','instructions retired'),('host_cycles','cycles elapsed'),
                      ('rss_bytes','maximum resident set size'),('footprint_bytes','peak memory footprint')]:
        result[key]=int(re.search(r'(\d+)\s+'+label,log).group(1))
    return result


def write(path,data):
    path.write_text(json.dumps(data,indent=2)+'\n')


def verify(path,refs):
    check((path/'full.csv').read_text().splitlines()[-1]=='LAYER0_END,33,221459','PC32 endpoint')
    for name,expected in refs.items():
        check(sha(path/name)==expected,'Receipt '+name)


def native_writes(raw,rows,oracle):
    header=struct.Struct('<III')
    beat=struct.Struct('<II16s')
    offset=0
    for pc in range(33):
        pos,index,count=header.unpack_from(raw,offset)
        offset+=header.size
        check((pos,index)==(0,pc),'Native PC sequence')
        if pc==0:
            check(count==0,'BEGIN writes')
            continue
        data=bytearray()
        address=rows[pc][9 if pc==22 else 10]
        for n in range(count):
            addr,strobe,word=beat.unpack_from(raw,offset)
            offset+=beat.size
            check(addr==address+n*16 and strobe==65535,'Native destination or strobe')
            data.extend(word)
        expected=oracle[str(pc)]
        check(rows[pc][2]==expected['op'] and len(data)==expected['bytes']
              and hashlib.sha256(data).hexdigest()==expected['sha256'],'Native payload PC '+str(pc))
    check(offset==len(raw),'Trailing native receipt')


def run(stage,out):
    os.setpriority(os.PRIO_PROCESS,0,20)
    for name,h in PINS.items():
        check(sha(stage/name)==h,'Pin '+name)
    for name,h in json.loads((HERE/'generated-inputs.json').read_text()).items():
        check(sha(stage/name)==h,'Generated input '+name)
    obj=stage/'obj'
    out.mkdir()
    commands=[shlex.split(line) for line in (stage/'compile.log').read_text().splitlines() if line.startswith('c++ ')]
    cc=next(c for c in commands if c[-2]==FAST)
    check([x for x in cc if x.startswith('-O')]==['-Os','-O1'],'Unexpected host flags')
    cc[cc.index('-O1')]='-O2'
    cc[cc.index('-o')+1]=str(out/FAST)
    cc[1:1]=['-MF',str(out/'hot.d')]
    # The original include tree is read-only. The sole compiler invocation writes
    # a new hot object and dependency file, then updates a copied archive.
    with (out/'compile.time').open('w') as log:
        subprocess.run(['/usr/bin/time','-l',*cc],cwd=obj,stderr=log,check=True,timeout=150)
    shutil.copyfile(obj/ARCHIVE,out/ARCHIVE)
    subprocess.run(['ar','r',ARCHIVE,FAST],cwd=out,check=True)
    members=subprocess.check_output(['ar','t',out/ARCHIVE],text=True).splitlines()
    original=subprocess.check_output(['ar','t',obj/ARCHIVE],text=True).splitlines()
    check(members==original and members.count(FAST)==1,'Archive members')
    for name in members:
        if name.startswith('__.SYMDEF'):
            continue  # ar rebuilds the directory when symbol offsets move.
        old=subprocess.check_output(['ar','p',obj/ARCHIVE,name])
        new=subprocess.check_output(['ar','p',out/ARCHIVE,name])
        check((old!=new)==(name==FAST),'Unexpected changed member '+name)
    link=next(c for c in commands if c[-1]=='Vobserved_decoder')
    link[link.index('ffn_system.o')]=str(stage/'layer01/bench.o')
    link[link.index(ARCHIVE)]=str(out/ARCHIVE)
    link[-1]=str(out/'o2')
    subprocess.run(link,cwd=obj,check=True)
    # Also link the unchanged full-request harness to the same new archive.
    full_link=link.copy()
    full_link[full_link.index(str(stage/'layer01/bench.o'))]='ffn_system.o'
    full_link[-1]=str(out/'Vobserved_decoder')
    subprocess.run(full_link,cwd=obj,check=True)
    ref=json.loads((HERE/'oracle.json').read_text())
    verify(stage/'layer01/run',ref)
    accepted=json.loads((stage/'layer01/run/result.json').read_text())
    rows={r[1]:r for line in (stage/'fixture/expected.tsv').read_text().splitlines()
          if (r:=list(map(int,line.split())))[0]==0 and r[1]<=32}
    gold=(stage/'layer01/run/writes.bin').read_bytes()
    native_writes(gold,rows,accepted['writes'])
    for index in (24,28,32):  # First accepted beat's address, strobe, data.
        corrupted=bytearray(gold);corrupted[index]^=1
        try:
            native_writes(corrupted,rows,accepted['writes'])
        except ValueError:
            pass
        else:
            raise ValueError('Native mutation escaped')
    check(accepted['matched_write_bytes']==53664 and len(accepted['writes'])==32,'Native oracle')
    receipt=dict(compiler=subprocess.check_output(['c++','--version'],text=True).splitlines()[0],
                 compile=stats(out/'compile.time'),fast_unit_sha256=sha(out/FAST),archive_sha256=sha(out/ARCHIVE),
                 candidate_probe_sha256=sha(out/'o2'),full_binary_sha256=sha(out/'Vobserved_decoder'),
                 base_probe_sha256=PINS['layer01/layer_probe'],n4_model_source_changed=False,
                 end_cycle=221459,scored_bytes=53664,scored_writes=32,runs=[])
    for i in range(6):
        mode='O1' if i%2==0 else 'O2'
        case=out/f'run-{i+1}-{mode}';case.mkdir()
        exe=stage/'layer01/layer_probe' if mode=='O1' else out/'o2'
        cmd=['/usr/bin/time','-l',exe,stage/'fixture','normal','300000','striped',case,'192','96']
        env=os.environ.copy();env.pop('N4_EMBED_PREFIX',None)
        with (case/'full.csv').open('w') as stdout,(case/'time.log').open('w') as stderr:
            subprocess.run(cmd,cwd=stage/'stage/memory',stdout=stdout,stderr=stderr,env=env,check=True,timeout=90)
        verify(case,ref)
        native_writes((case/'writes.bin').read_bytes(),rows,accepted['writes'])
        sample=dict(mode=mode,**stats(case/'time.log'))
        receipt['runs'].append(sample)
        write(out/'partial.json',receipt)
        print(i+1,sample,flush=True)
    receipt['medians']={mode:{key:statistics.median(
        r[key] for r in receipt['runs'] if r['mode']==mode) for key in ('wall_s','cpu_s','instructions','host_cycles')}
        for mode in ('O1','O2')}
    write(out/'result.json',receipt)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args();run(a.stage.resolve(),a.out.resolve())
