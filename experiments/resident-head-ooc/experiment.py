"""Freeze or inspect the three-point resident-head OOC experiment. Requires Python 3.10+."""
import argparse
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ARCHIVE = '0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec'
PHYSICAL = 'cb952992c6248db7253c5cc91efaf6c4eefbde1d'
RTL = '692b0fa99a6774530a119c5d3be207e87f4090b2'
PERIODS = ('8.000','6.000','5.000')
SCOPE = ('full','head_to_head','launch_to_head','head_to_capture','input_to_launch','capture_to_output')
COVERAGE = {'no_clock','constant_clock','unconstrained_internal_endpoints','no_input_delay','no_output_delay',
            'multiple_clock','loops','partial_input_delay','partial_output_delay','latch_loops'}
ARTIFACTS = {'route.rpt','drc.rpt','clocks.rpt','coverage.rpt','timing.rpt','utilization.rpt',
             'hierarchy.rpt','head-utilization.rpt','paths.tsv','vivado.log'} | {
                 f'{scope}-{delay}.rpt' for scope in SCOPE for delay in ('max','min')}

def need(condition, reason):
    if not condition:
        raise ValueError(reason)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def sums(root, files):
    return ''.join(f'{digest((root/name).read_bytes())}  {name}\n' for name in sorted(files))

def require_sums(root, filename, allowed):
    rows = (root/filename).read_text().splitlines()
    expected = [line.split('  ',1)[1] for line in rows]
    need(len(set(expected))==len(expected) and set(expected)==set(allowed), 'incorrect file set: '+filename)
    need(sorted(rows)==sorted(sums(root,expected).splitlines()), 'digest mismatch: '+filename)

def wrap(root):
    head = next((root/'stage/rtl').glob('*_gemma_resident_head.sv'))
    full = next((root/'stage/rtl').glob('*_gemma_decoder_kv260.sv')).read_text()
    inst = full.split('gemma_resident_head head(',1)[1].split(');',1)[0]
    unused = set(re.findall(r'\.(\w+)\(\)',inst))
    need(unused == {'trace_valid','trace_id','trace_score','capability','body_capability','ffn_phase',
                    'ffn_hidden_valid','ffn_hidden_index','ffn_hidden_block'}, 'integration output bindings')
    need('wire selected_head=cmd_op==14 || cmd_op==16 || cmd_op==17;' in full,'opcode routing')
    with tempfile.TemporaryDirectory() as directory:
        j = Path(directory)/'pins.json'
        subprocess.run(['yosys','-q','-p',f'read_verilog -sv -lib "{head}"; write_json "{j}"'],check=True)
        model = json.loads(j.read_bytes())['modules']['gemma_resident_head']
    params = {k:int(v,2) for k,v in model['parameter_default_values'].items()}
    need(params == {'VOCAB_ROWS':262144,'BODY_PORTS':4},'physical default parameters')
    ports, regs, connections = [], [], []
    for pin, details in model['ports'].items():
        direction = details['direction']
        bits = len(details['bits'])
        width = '' if bits==1 else f'[{bits-1}:0] '
        if pin in unused:
            connections.append(f'.{pin}()')
            continue
        ports.append(f'{direction} wire {width}{pin}')
        if pin=='clk':
            connections.append('.clk(clk)')
        elif direction=='input':
            regs.extend([f'(* DONT_TOUCH="TRUE" *) reg {width}launch_{pin};',
                         f'always @(posedge clk) launch_{pin} <= {pin};'])
            connections.append(f'.{pin}(launch_{pin})')
        else:
            regs.extend([f'wire {width}from_{pin};',f'(* DONT_TOUCH="TRUE" *) reg {width}capture_{pin};',
                         f'always @(posedge clk) capture_{pin} <= from_{pin};',f'assign {pin} = capture_{pin};'])
            connections.append(f'.{pin}(from_{pin})')
    (root/'head_ooc.sv').write_text('module head_ooc(\n    '+',\n    '.join(ports)+'\n);\n'+'\n'.join(regs)+
        '\n(* keep_hierarchy="yes" *) gemma_resident_head dut(\n    '+',\n    '.join(connections)+'\n);\nendmodule\n')
    return params

def prepare(archive, destination):
    data = archive.read_bytes()
    need(digest(data)==ARCHIVE,'wrong img03 archive')
    need(not destination.exists(),'destination already exists')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        root = Path(tmp)/'recipe'
        stage = root/'stage'
        stage.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for member in tar:
                parts = Path(member.name).parts
                need(member.isfile() and parts and not Path(member.name).is_absolute() and '..' not in parts,'unsafe archive')
                path=stage/member.name
                need(not path.exists(),'duplicate archive entry')
                path.parent.mkdir(exist_ok=True,parents=True)
                path.write_bytes(tar.extractfile(member).read())
        require_sums(stage,'SHA256SUMS',[str(p.relative_to(stage)) for p in stage.rglob('*') if p.is_file() and p.name!='SHA256SUMS'])
        meta=json.loads((stage/'source-manifest.json').read_bytes())
        need(meta['source_commit']==PHYSICAL and meta['m4']['hardware_commit']==RTL and meta['m4']['read_lines']==1,'source profile')
        need(meta['defines']==['GQA_FOLDED_EXP','GQA_OUTPUT_LOOKAHEAD'],'production defines')
        params=wrap(root)
        for filename in ('run.sh','route.tcl','experiment.py','boundary.xdc.in'):
            shutil.copyfile(HERE/filename,root/filename)
        for period in PERIODS:
            (root/f'boundary-{period}.xdc').write_text((root/'boundary.xdc.in').read_text().replace('PERIOD_NS',period))
        (root/'binding.json').write_text(json.dumps({'img03_archive':ARCHIVE,'physical':PHYSICAL,'hardware':RTL,
            'top':'head_ooc','dut':'gemma_resident_head','periods_ns':PERIODS,'params':params,
            'roms':meta['rom_files'],'defines':meta['defines']},indent=2)+'\n')
        inputfiles=[str(p.relative_to(root)) for folder in ('rtl','include','memory') for p in (stage/folder).iterdir() if p.is_file()]
        (root/'stage-files.txt').write_text(''.join(n+'\n' for n in sorted(inputfiles)))
        names=[str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()]
        (root/'SHA256SUMS').write_text(sums(root,names))
        root.rename(destination)
    return digest((destination/'SHA256SUMS').read_bytes())

def usage(path):
    fields={'CLB LUTs':'lut','CLB Registers':'ff','DSPs':'dsp','RAMB36/FIFO*':'ramb36_or_fifo',
            'RAMB18':'ramb18','URAM':'uram','Block RAM Tile':'bram_tiles'}
    values={}
    for line in path.read_text().splitlines():
        cells=[s.strip() for s in line.strip('|').split('|')]
        if len(cells)>1 and cells[0] in fields:
            key=fields[cells[0]]
            need(key not in values or values[key]==float(cells[1]),'inconsistent utilization '+key)
            values[key]=float(cells[1])
            need(values[key]>=0 and math.isfinite(values[key]),'invalid utilization')
    need(set(values)==set(fields.values()),'missing utilization rows: '+str(path))
    return values

def summary(path):
    s=path.read_text()
    line=re.search(r'^\s+WNS\(ns\).*WPWS\(ns\).*\n[ -]+\n([^\n]+)',s,re.M)
    need(line,'missing timing summary')
    v=[float(t) for t in line[1].split()]
    need(len(v)==12 and all(math.isfinite(t) for t in v) and all(v[i]>0 for i in (3,7,11)),'timing endpoint data')
    return {'setup_slack_ns':v[0],'hold_slack_ns':v[4],'pulse_width_slack_ns':v[8],
            'failing_setup':int(v[2]),'failing_hold':int(v[6]),'failing_pulse_width':int(v[10])}

def route(path):
    data=path.read_text()
    def count(name):
        m=re.search('# of '+name+r'\.+\s*:\s*(\d+)\s*:',data)
        need(m,'missing route count '+name)
        return int(m[1])
    total,done,errors=(count(s) for s in ('routable nets','fully routed nets','nets with routing errors'))
    need(total>0 and done==total and errors==0,'routing incomplete')
    return total

def collect(root, results, pin):
    need(digest((root/'SHA256SUMS').read_bytes())==pin,'unrecognized recipe')
    files=[str(p.relative_to(root)) for p in root.rglob('*') if p.is_file() and p!=root/'SHA256SUMS']
    require_sums(root,'SHA256SUMS',files)
    allrows={}
    for period in PERIODS:
        d=results/period
        need((d/'recipe.sha256').read_text().strip()==pin,'wrong result recipe')
        require_sums(d,'reports.sha256',ARTIFACTS)
        for filename in ARTIFACTS:
            need((d/filename).stat().st_size>0,'empty result: '+filename)
        log=(d/'vivado.log').read_text()
        end=re.findall(r'^HEAD_OOC_DONE xck26-sfvc784-2LV-c (\S+) (\d+)$',log,re.M)
        need(len(end)==1 and end[0][0]==period and not re.search(r'^ERROR:',log,re.M),'Vivado target or termination mismatch')
        coverage={k:int(v) for k,v in re.findall(r'checking (\w+) \((\d+)\)',(d/'coverage.rpt').read_text())}
        need(COVERAGE<=coverage.keys() and not any(coverage[k] for k in COVERAGE),'unconstrained or ambiguous timing')
        groups={}
        with (d/'paths.tsv').open() as f:
            for row in csv.DictReader(f,delimiter='\t'):
                key=(row['scope'],row['delay'])
                need(key not in groups and row['start'] and row['end'],'missing or duplicate timing endpoints')
                slack=float(row['slack_ns'])
                need(math.isfinite(slack),'nonfinite timing path')
                groups[key]={'slack_ns':slack,'start':row['start'],'end':row['end']}
        need(set(groups)=={(s,t) for s in SCOPE for t in ('max','min')},'incomplete timing path groups')
        timing=summary(d/'timing.rpt')
        for label,delay in [('setup_slack_ns','max'),('hold_slack_ns','min')]:
            need(abs(timing[label]-groups['full',delay]['slack_ns'])<=0.002,'inconsistent global slack')
        met=all(timing[n]>=0 for n in ('setup_slack_ns','hold_slack_ns','pulse_width_slack_ns')) and \
            all(timing[n]==0 for n in ('failing_setup','failing_hold','failing_pulse_width')) and end[0][1]=='0'
        allrows[period]={'isolated_timing_met':met,'blocking_drc':int(end[0][1]),'routed_nets':route(d/'route.rpt'),
                         'coverage':coverage,'timing':timing,'groups':{s+':'+t:v for (s,t),v in groups.items()},
                         'head_only':usage(d/'head-utilization.rpt'),'including_boundary_registers':usage(d/'utilization.rpt')}
    return {'scope':'isolated OOC head; whole-chip fit, board throughput and CDC unmeasured','recipe_sha256':pin,'points_ns':allrows}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest='action',required=True)
    p=sub.add_parser('prepare');p.add_argument('archive',type=Path);p.add_argument('new_recipe',type=Path)
    p=sub.add_parser('collect');p.add_argument('recipe',type=Path);p.add_argument('results',type=Path);p.add_argument('expected_digest')
    p=sub.add_parser('verify');p.add_argument('recipe',type=Path);p.add_argument('expected_digest')
    a=ap.parse_args()
    if a.action=='prepare':print(prepare(a.archive,a.new_recipe.resolve()))
    elif a.action=='collect':print(json.dumps(collect(a.recipe,a.results,a.expected_digest),indent=2))
    else:
        root=a.recipe
        need(digest((root/'SHA256SUMS').read_bytes())==a.expected_digest,'unexpected manifest')
        require_sums(root,'SHA256SUMS',[str(p.relative_to(root)) for p in root.rglob('*') if p.is_file() and p!=root/'SHA256SUMS'])
        print('verified')

if __name__=='__main__':
    main()
