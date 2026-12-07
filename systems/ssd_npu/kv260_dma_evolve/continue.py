"""Bounded, resumable offline agent rounds; there is no board or EDA operation in this runner."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from statistics import median
import uuid

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]/'scripts/agent-harness'))
import meter
import stage_profile as stages

CHOICES={'driver_wait':'outside_kernel_in_ioctl','result_copy':'return','device_execution':'device','other_kernel':'other_kernel','submission':'outside_ioctl_in_submit'}
read=lambda p:json.loads(p.read_text())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def record(path,data):
    meter.atomic_write(path,data,exclusive=True)

def dispatch(root,slot,metrics,trigger):
    d=root/f'round-{slot:02}'
    d.mkdir()
    contract=read(HERE/'contract.json')
    uid=uuid.uuid4().hex
    base=meter.new_record(uid,'experiment','claude','sonnet')
    base.update(round_id=str(slot),candidate='gen1-writeback',role='offline-measurement-planner',cohort=contract['id'])
    record(d/'dispatch.json',{'utc':meter.utc_now(),'job_id':uid,'trigger':trigger,
           'parent':contract['source_parent'],'contract_sha256':sha(HERE/'contract.json'),
           'provider':'claude','allowed_stage_checks':CHOICES,'metrics':metrics,
           'scope':'read-only analysis of already measured host/PL request timing'})
    meter.atomic_write(d/'metrics.json',base)
    prompt=('You are planning an offline KV260 layer-zero FFN timing decomposition. '
            'Choose exactly one stage from '+json.dumps(CHOICES)+'. Pick the stage which has the largest '
            'observed median contribution in the supplied spectrum. Return only JSON {"stage":"STAGE"}. '
            'The host dispatcher will actually calculate the per-round removable-time ceiling for that stage. '
            'No tool use or hardware changes. Observations: '+json.dumps(metrics))
    argv,stdin=meter.cli('claude','sonnet',prompt,90)
    schema={'type':'object','properties':{'stage':{'type':'string','enum':list(CHOICES)}},'required':['stage'],'additionalProperties':False}
    argv+=['--json-schema',json.dumps(schema)]
    started=time.monotonic()
    raw='';code=None;status='failed'
    try:
        with tempfile.TemporaryDirectory(prefix='kv260-offline-') as cwd, tempfile.TemporaryFile(mode='w+t') as inp, tempfile.TemporaryFile(mode='w+t') as out:
            inp.write(stdin);inp.seek(0)
            proc=subprocess.Popen(argv,stdin=inp,stdout=out,stderr=subprocess.DEVNULL,cwd=cwd,start_new_session=True)
            try:
                while proc.poll() is None:
                    if (root/'STOP').exists() or time.monotonic()-started>=90:
                        status='stopped' if (root/'STOP').exists() else 'timeout'
                        os.killpg(proc.pid,signal.SIGKILL)
                        break
                    time.sleep(.2)
                code=proc.wait()
                if code==0:
                    status='completed'
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid,signal.SIGKILL);proc.wait()
            out.seek(0);raw=out.read()
    except OSError as err:
        base['error_type']=type(err).__name__
    base.update(meter.parse_output('claude',raw),status=status,exit_code=code,
                elapsed_s=round(time.monotonic()-started,3),finished_at=meter.utc_now())
    parsed={}
    if status=='completed':
        try:
            envelope=json.loads(raw)
            if envelope.get('is_error'):
                raise ValueError('provider error')
            base['provider_cost_basis']=sorted({m.get('costBasis','unknown') for m in envelope.get('modelUsage',{}).values()})
            payload=envelope['result'].strip().removeprefix('```json').removesuffix('```').strip()
            parsed=envelope.get('structured_output') or json.loads(payload)
            if set(parsed)!={'stage'} or parsed['stage'] not in CHOICES:
                raise ValueError('invalid response')
        except (ValueError,KeyError,TypeError):
            base['status']='invalid_response';parsed={}
    meter.atomic_write(d/'metrics.json',base)
    if parsed:
        key=CHOICES[parsed['stage']]
        r=metrics['rounds']
        time_gains=[x['pfl_s']/(x['pfl_s']-x['stages_s'][key])-1 for x in r]
        record(d/'analysis.json',{'utc':meter.utc_now(),'selected':parsed['stage'],
               'source_stage':key,'chosen_largest_observed':metrics['median_component_ms'][key]==max(metrics['median_component_ms'].values()),
               'round_stage_ms':[1000*x['stages_s'][key] for x in r],
               'round_zero_cost_gain_vs_same_mmio':time_gains,'median_zero_cost_gain_vs_same_mmio':median(time_gains),
               'classification':'counterfactual only; matched current board evidence required','champion_changed':False})
    record(d/'finished.json',{'utc':meter.utc_now(),'status':base['status'],'analysis_available':bool(parsed),'champion_changed':False})

def read_trigger(path):
    data=read(path)
    fields={'generation','decision','sha256','evidence','next_measurement'}
    if set(data)!=fields or data['generation']!=1 or data['decision'] not in ('accepted','rejected','incomplete'):
        raise ValueError('bad handback')
    evidence=Path(data['evidence'])
    if not evidence.is_file() or sha(evidence)!=data['sha256']:
        raise ValueError('missing or mismatched qualification evidence')
    if not isinstance(data['next_measurement'],str) or len(data['next_measurement'])>256:
        raise ValueError('invalid handback label')
    # A file may release the next preparatory job. Acceptance is owned exclusively by the board validator.
    return {'evidence_sha256':data['sha256'],'source_decision':data['decision'],'generation':1,'next_measurement':data['next_measurement']}

def tick(root):
    if (root/'STOP').exists():return 'stopped'
    baseline=root.parent/'board/baseline/model/manifest.json'
    if baseline.is_file() and read(baseline).get('end') and not (root/'fresh-baseline.json').exists():
        from live_baseline import verify
        record(root/'fresh-baseline.json',verify(baseline.parent,HERE))
    rounds=sorted(root.glob('round-*'))
    if any(not (d/'finished.json').exists() for d in rounds):
        # Reserving the budget before launch avoids paying twice after abrupt controller death.
        return 'needs_reconciliation'
    m=stages.from_rows([json.loads(l) for l in stages.SEED.read_text().splitlines()])
    if not rounds:
        dispatch(root,1,m,{'prior_rejected_ffn_sha256':sha(stages.SEED),'action':'host-overhead attribution'})
        return 'awaiting_handback'
    if len(rounds)==1 and not (rounds[0]/'analysis.json').exists():
        dispatch(root,2,m,{'prior_job_status':read(rounds[0]/'finished.json')['status'],'action':'one structured-output recovery'})
        return 'awaiting_handback'
    p=root/'handback.json'
    gate=root.parent/'review/gen1-board.json'
    if gate.is_file() and not p.exists():
        result=read(gate)
        if result.get('phase')!='gen1_matched_three_arm' or not isinstance(result.get('rate_criterion'),bool) or result.get('runs',0)<42:
            return 'awaiting_handback'
        if set(result.get('median_tokens_s',{}))!={'native','mmio','dma'} or not result.get('verified_traces'):
            return 'awaiting_handback'
        passed=result['rate_criterion']
        save_next='evaluate wider verified prefill coverage' if not passed else 'qualify winning transport on another workload'
        record(p,dict(generation=1,decision='accepted' if passed else 'rejected',sha256=sha(gate),evidence=str(gate.resolve()),next_measurement=save_next))
    if p.is_file():
        trigger=read_trigger(p)
        # A second, conditional analysis removes the first selected interval and asks for the largest remaining one.
        prior=rounds[0]/'analysis.json'
        if prior.exists():
            stage=read(prior)['source_stage']
            for r in m['rounds']:
                r['stages_s'][stage]=0
            m['median_component_ms'][stage]=0
            trigger['excluded_already_studied_stage']=stage
        if len(rounds)<2:
            dispatch(root,2,m,trigger)
        elif not (root/'handback-received.json').exists():
            record(root/'handback-received.json',dict(trigger,utc=meter.utc_now(),next_action='independent review and measured bottleneck selection',champion_changed=False))
        return 'budget_complete'
    return 'awaiting_handback'

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('action',choices=('run','watch','status','stop','resume'))
    a.add_argument('state',type=Path)
    args=a.parse_args();root=args.state.resolve();root.mkdir(exist_ok=True,parents=True)
    if args.action=='stop':
        (root/'STOP').touch();return
    if args.action=='status':
        print(json.dumps({'state':read(root/'status.json') if (root/'status.json').exists() else None,'stop_requested':(root/'STOP').exists(),'rounds':[{'name':d.name,'status':read(d/'finished.json') if (d/'finished.json').exists() else 'reserved'} for d in sorted(root.glob('round-*'))]},indent=2));return
    with (root/'lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit('already running')
        if args.action=='resume':(root/'STOP').unlink(missing_ok=True)
        if not (root/'opened.json').exists():record(root/'opened.json',{'unix':time.time(),'utc':meter.utc_now()})
        deadline=read(root/'opened.json')['unix']+6*3600
        while True:
            state='deadline_reached' if time.time()>=deadline else tick(root)
            if (root/'STOP').exists():state='stopped'
            meter.atomic_write(root/'status.json',{'state':state,'updated_at':meter.utc_now(),'pid':os.getpid(),'board_access':False,'max_calls':2})
            if args.action=='run' or state!='awaiting_handback':break
            for _ in range(15):
                if (root/'STOP').exists() or (root/'handback.json').exists():break
                time.sleep(1)

if __name__=='__main__':main()
