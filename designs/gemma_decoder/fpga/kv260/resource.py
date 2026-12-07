"""Map the full decoder hierarchy using one host process with a measured RSS ceiling."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time

def breakdown(stat,top):
    """Inclusive primitive counts of every module definition and its instance count below the top."""
    modules=stat['modules'];names={n.lstrip('\\'):n for n in modules};done={}
    def total(name):
        if name not in done:
            sums={'lut':0,'ff':0,'dsp':0,'bram':0}
            for kind,count in modules[name].get('num_cells_by_type',{}).items():
                child=names.get(kind.lstrip('\\'))
                if child:
                    for k,v in total(child).items():sums[k]+=count*v
                elif kind[:3]=='LUT' and kind[3:].isdigit():sums['lut']+=count
                elif kind.startswith('FD'):sums['ff']+=count
                elif kind=='DSP48E2':sums['dsp']+=count
                elif kind.startswith('RAMB'):sums['bram']+=count
            done[name]=sums
        return done[name]
    instances={}
    def walk(name,times):
        instances[name]=instances.get(name,0)+times
        for kind,count in modules[name].get('num_cells_by_type',{}).items():
            child=names.get(kind.lstrip('\\'))
            if child:walk(child,times*count)
    walk(names[top],1)
    rows=[{'module':n.lstrip('\\'),'instances':k,'each':total(n),'all_instances_lut':k*total(n)['lut']} for n,k in instances.items()]
    return sorted(rows,key=lambda r:-r['all_instances_lut'])
def main():
    a=argparse.ArgumentParser();a.add_argument('stage',type=Path);a.add_argument('out',type=Path)
    a.add_argument('--max-mib',type=int,default=1792);args=a.parse_args()
    stage=args.stage.resolve();out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    files=sorted(p for p in (stage/'rtl').iterdir() if p.name!='gemma_resident_top.v')
    # Defer specialization so unselected legacy ROM variants do not create phantom inputs.
    def q(path):return '"'+str(path).replace('\\','\\\\').replace('"','\\"')+'"'
    # Yosys keeps quote characters in -I, so the include directory is given relative to the run directory.
    script='read_verilog -defer -sv -DGQA_FOLDED_EXP -DGQA_OUTPUT_LOOKAHEAD -I../include '+ ' '.join(q(p) for p in files)
    script+='\nhierarchy -check -top gemma_decoder_kv260\nsynth_xilinx -family xcup -noiopad -top gemma_decoder_kv260\ncheck\n'
    script+='tee -o '+q(out/'mapped.json')+' stat -json -top gemma_decoder_kv260\n'
    (out/'full.ys').write_text(script)
    peak=0;limited=False;t=time.monotonic()
    with (out/'yosys.log').open('w') as log:
        proc=subprocess.Popen(['nice','-n','15','yosys','-Q','-s',out/'full.ys'],cwd=stage/'memory',
            start_new_session=True,stdout=log,stderr=subprocess.STDOUT)
        while proc.poll() is None:
            snapshot=subprocess.check_output(['ps','-axo','pgid=,rss='],text=True)
            used=sum(int(row[1]) for line in snapshot.splitlines() if len(row:=line.split())==2 and row[0]==str(proc.pid))
            peak=max(peak,used)
            if used>args.max_mib*1024:
                limited=True;os.killpg(proc.pid,signal.SIGTERM)
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL)
                break
            time.sleep(.3)
        code=proc.wait()
    report={'status':'mapped' if code==0 else ('rss-ceiling' if limited else 'tool-failure'),
        'rc':code,'sampled_peak_mib':round(peak/1024,2),'limit_mib':args.max_mib,
        'wall_seconds':round(time.monotonic()-t,2),'scope':'all real decoder RTL, PS and SmartConnect excluded'}
    if code==0:
        stat=json.loads((out/'mapped.json').read_text());cells=stat['design']['num_cells_by_type']
        rows=breakdown(stat,'gemma_decoder_kv260')
        # Nested modules are counted inside their parents too, so rows do not add up to the total.
        if rows[0]['each']['lut']!=sum(cells.get('LUT'+str(i),0) for i in range(1,7)):raise ValueError('hierarchy totals differ')
        (out/'breakdown.json').write_text(json.dumps(rows,indent=1)+'\n')
        lut=sum(cells.get('LUT'+str(i),0) for i in range(1,7))
        ff=sum(v for k,v in cells.items() if k.startswith('FD'))
        report.update(raw_lut1_6=lut,flipflops=ff,block_ram36=cells.get('RAMB36E2',0),
            block_ram18=cells.get('RAMB18E2',0),uram=cells.get('URAM288',0)+cells.get('URAM288_BASE',0),
            dsp=cells.get('DSP48E2',0),minimum_slices_from_lut_ff=max((lut+7)//8,(ff+15)//16))
    (out/'resource.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(code if code>=0 else 1)
if __name__=='__main__':main()
