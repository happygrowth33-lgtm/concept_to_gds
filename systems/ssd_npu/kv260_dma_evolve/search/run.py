"""A metered offline hardware design search. Every mutation is independently replayed."""
import argparse
import csv
import fcntl
import hashlib
import itertools
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile
import time
from statistics import mean

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[3]/'scripts/agent-harness'))
import meter

DIMS={'bits':range(3,8),'group':[8,16,32,64,128,256],'seed':[0,2]}
START={'bits':6,'group':128,'seed':0}
LIMIT=4
FILES=('head_screen.cpp','q40_gate.c','q40_gate.h','cases.bin','inputs.json','evaluator')

def read(p):return json.loads(p.read_text())
def save(p,x):meter.atomic_write(p,x,exclusive=True)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def name(c):return '-'.join(str(c[k]) for k in DIMS)

def runproc(argv,stdout,stdin,root,timeout,cwd):
    proc=subprocess.Popen(argv,cwd=cwd,stdin=stdin,stdout=stdout,stderr=subprocess.DEVNULL,start_new_session=True)
    start=time.monotonic()
    try:
        while proc.poll() is None:
            if (root/'STOP').exists() or time.monotonic()-start>timeout:
                os.killpg(proc.pid,signal.SIGKILL)
                proc.wait()
                raise RuntimeError('stopped' if (root/'STOP').exists() else 'timeout')
            time.sleep(.2)
        if proc.returncode:raise RuntimeError(f'child exit {proc.returncode}')
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid,signal.SIGKILL);proc.wait()

def proposer(out,root,parent,score,history):
    seen={name(START)}|{name(x['candidate']) for x in history if 'candidate' in x}
    options=[dict(zip(DIMS,v)) for v in itertools.product(*DIMS.values())]
    options={name(x):x for x in options if name(x) not in seen and sum(x[k]!=parent[k] for k in DIMS)==1}
    schema={'type':'object','properties':{'candidate':{'type':'string','enum':list(options)},'hypothesis':{'type':'string','maxLength':280}},'required':['candidate','hypothesis'],'additionalProperties':False}
    prompt='Propose one genuine mutation of a dual-AXI-port FPGA vocabulary output head. Bits trade conservative dot-product upper-bound tightness against coarse weight bytes. Group size trades table bytes for exact-refinement rows. The midpoint seed reads two exact rows early and tightens the threshold. One 16-byte beat per port per ideal cycle; exact Q40 top two is mandatory. Choose one legal untried one-knob mutation and state a specific mechanism. Optimize mean ideal cycles on 16 short decode steps. Separate storage cases are reserved for confirmation after the search. Only parent/earlier training feedback is provided. ' + json.dumps({'parent':parent,'observations':score,'earlier':history,'legal':list(options)})
    argv,rawin=meter.cli('claude','sonnet',prompt,90);argv+=['--json-schema',json.dumps(schema)]
    job=meter.new_record(out.name,'experiment','claude','sonnet')
    job.update(role='microarchitecture-proposer',candidate=name(parent),cohort='head-q40-offline',round_id=out.name)
    save(out/'reservation.json',{'parent':parent,'legal':list(options),'started_at':meter.utc_now(),'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest()})
    start=time.monotonic(); raw=''; proposal=None
    with tempfile.TemporaryDirectory() as t, tempfile.TemporaryFile(mode='w+t') as inp,tempfile.TemporaryFile(mode='w+t') as stdout:
        inp.write(rawin);inp.seek(0)
        try:
            runproc(argv,stdout,inp,root,90,t)
            job['status']='completed'
        except (RuntimeError,OSError) as e:
            job['status']='failed';job['reason']=str(e)
        stdout.seek(0);raw=stdout.read()
    job.update(meter.parse_output('claude',raw),elapsed_s=round(time.monotonic()-start,3),finished_at=meter.utc_now())
    try:
        obj=json.loads(raw);structured=obj.get('structured_output') or json.loads(obj['result'].strip().removeprefix('```json').removesuffix('```').strip())
        choice=options[structured['candidate']]
        if job['status']=='completed' and not obj.get('is_error') and isinstance(structured['hypothesis'],str):
            proposal={'candidate':choice,'hypothesis':structured['hypothesis'][:280]}
        job['provider_cost_basis']=sorted({v.get('costBasis','unknown') for v in obj['modelUsage'].values()})
    except (KeyError,TypeError,ValueError): pass
    save(out/'usage.json',job)
    if proposal:save(out/'proposal.json',proposal)
    return proposal

def verify_result(path,decoder,config,split):
    x=read(path);rows=x['records']
    frozen=read(HERE/'protocol.json')
    if any(x['frozen_sha256'].get(k)!=frozen['evaluator_sha256'][k] for k in ('cases.bin','q40_gate.c','q40_gate.h')) or x['model_sha256']!=frozen['model_sha256'] or x['scorer_sha256']!=frozen['evaluator_sha256']['head_screen.cpp']:
        raise ValueError('evaluator source/data drift')
    if x['raw_sha256']!=sha(path.with_name('cases.csv')) or 'PASS ' not in path.with_name('negative.log').read_text():
        raise ValueError('raw data or negative controls missing')
    with path.with_name('cases.csv').open() as f:
        raw=[{k:int(v) for k,v in item.items()} for item in csv.DictReader(f)]
    if raw!=rows:raise ValueError('normalized result differs from raw replay')
    if x['config']!=dict(config,split=split):raise ValueError('wrong evaluated configuration')
    captures=(decoder/'cases.bin').read_bytes()
    cases=read(decoder/'inputs.json')['cases']
    expect=[i for i,c in enumerate(cases) if c[0]==split]
    if [r['case'] for r in rows]!=expect or len(rows)!=16:raise ValueError('wrong split or incomplete')
    costs=[];bytes_=[];survivors=[]
    for row in rows:
        i=row['case'];offset=i*712+680
        top=struct.unpack_from('<iqiqQ',captures,offset)
        if tuple(row[k] for k in ('first','first_q40','second','second_q40','certificate_radius'))!=top or row['certificate_id']!=cases[i][2]:
            raise ValueError('independent signed rankings or radius mismatch')
        if any(row[k]!=1 for k in ('certified','arithmetic_safe','raw_row_bound_pass')) or row['scan_coverage']!=262144 or row['checked_rows']!=262144 or any(row[k]!=config[k] for k in DIMS):
            raise ValueError('certification or parameter mismatch')
        if (row['reference_first'],row['reference_first_q40'],row['reference_second'],row['reference_second_q40'])!=top[:4]:raise ValueError('full scan drift')
        group=config['group']; width=((40+80*config['bits']+15)//16)*16
        g0,g1=row['groups0'],row['groups1'];a,b=row['seed_reads0'],row['seed_reads1']
        if not (0<=g0<=131072//group and 0<=g1<=131072//group and a+b==config['seed']):raise ValueError('access counts')
        cycles=(width*131072+688)//16+43*max(a,b)+(max(g0,g1)*group*680)//16
        weight=width*262144+(g0+g1)*group*680
        if row['ideal_dual_port_cycles']!=cycles or row['weight_bytes']!=weight or row['max_table_bytes']!=8*262144//group:raise ValueError('modeled score')
        costs.append(cycles);bytes_.append(weight+1376+688*config['seed']);survivors.append((g0+g1)*group)
    return dict(ideal_cycles_mean=mean(costs),bus_bytes_mean=mean(bytes_),refined_rows_mean=mean(survivors),table_bytes=row['max_table_bytes'],exact_cases=len(rows))

def evaluate(out,engine,config,split,root):
    if not (out/'result.json').exists():
        with tempfile.TemporaryDirectory(prefix='head-eval-',dir=root) as tmp:
            target=Path(tmp)/'run'
            cmd=[str(engine/'evaluator'),'--split',split,'--out',str(target)]
            for k,v in config.items():cmd+=['--'+k,str(v)]
            runproc(cmd,subprocess.DEVNULL,subprocess.DEVNULL,root,150,tmp)
            target.rename(out)
    return verify_result(out/'result.json',engine,config,split)

def campaign(root,engine):
    protocol=read(HERE/'protocol.json')
    if any(sha(engine/k)!=v for k,v in protocol['evaluator_sha256'].items()):raise ValueError('frozen evaluation sources changed')
    parent=START;history=[]
    for i in range(1,LIMIT+1):
        if (root/'STOP').exists():return
        out=root/f'g{i:02}';out.mkdir(exist_ok=True)
        receipt=out/'decision.json'
        if not receipt.exists():
            prior=evaluate(out/'parent',engine,parent,'short',root)
            if (out/'proposal.json').exists(): proposal=read(out/'proposal.json')
            elif (out/'reservation.json').exists():proposal=None
            else:proposal=proposer(out,root,parent,prior,history)
            if proposal is None:
                row={'round':i,'parent':parent,'status':'provider_failed_or_interrupted','selected':parent}
            else:
                c=proposal['candidate']
                try:
                    metrics=evaluate(out/'child',engine,c,'short',root)
                except (RuntimeError,ValueError,OSError) as e:
                    if (root/'STOP').exists():return
                    row=dict(round=i,parent=parent,candidate=c,status='candidate_validation_failed',
                             reason=str(e),parent_metrics=prior,selected=parent,physical_champion_changed=False)
                else:
                    keep=metrics['ideal_cycles_mean']<prior['ideal_cycles_mean']
                    row=dict(round=i,parent=parent,candidate=c,status='selected_offline' if keep else 'rejected_offline',
                             parent_metrics=prior,candidate_metrics=metrics,selected=c if keep else parent,
                             physical_champion_changed=False)
            row['utc']=meter.utc_now();save(receipt,row)
        row=read(receipt)
        if row['parent']!=parent:raise ValueError('lineage parent mismatch')
        history.append(row);parent=row['selected']
    summary=root/'complete.json'
    if not summary.exists():
        control=evaluate(root/'confirmation-parent',engine,START,'storage',root)
        confirmation=evaluate(root/'confirmation-selected',engine,parent,'storage',root)
        save(summary,dict(status='budget_complete',selected_offline=parent,training_rounds=LIMIT,
            confirmation_parent=control,confirmation_selected=confirmation,
            confirmation_improved=confirmation['ideal_cycles_mean']<control['ideal_cycles_mean'],
            scope='Cross-prompt confirmation on previously captured inputs. No physical or unobserved holdout result.',
            physical_champion_changed=False,finished_at=meter.utc_now()))

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=['run','stop','resume','status']);cli.add_argument('state',type=Path)
    cli.add_argument('--evaluator-dir',type=Path);a=cli.parse_args();root=a.state.resolve();root.mkdir(exist_ok=True,parents=True)
    if a.action=='status':
        print(json.dumps({'stopped':(root/'STOP').exists(),'complete':read(root/'complete.json') if (root/'complete.json').exists() else None,'rounds':[read(d) for d in sorted(root.glob('g*/decision.json'))],'in_progress':[p.parent.name for p in root.glob('g*/reservation.json') if not (p.parent/'decision.json').exists()]},indent=2))
    elif a.action=='stop':(root/'STOP').touch()
    else:
        if not a.evaluator_dir:cli.error('specify --evaluator-dir')
        with (root/'lock').open('a') as f:
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise SystemExit('campaign already running')
            if a.action=='resume':(root/'STOP').unlink(missing_ok=True)
            campaign(root,a.evaluator_dir.resolve())
