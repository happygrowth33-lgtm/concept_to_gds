"""Run the serial and paired slices from the same packed native fixture and ingress model."""
from pathlib import Path
import subprocess
import argparse
import hashlib
import json
import re

design=Path(__file__).resolve().parents[1]
lane=design.parent/'gemma_q8_exact/rtl'
hardfloat=lane/'hardfloat'
src=[design/'rtl/gemma_prefill_pair.sv',lane/'gemma_q8_exact.sv',*sorted(hardfloat.glob('*.v'))]
def run(command, cwd, expected=0):
    r=subprocess.run(command,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if r.returncode!=expected: raise RuntimeError(f"{command[0]} exited {r.returncode}\n{r.stdout[-2500:]}")
    return r.stdout
p=argparse.ArgumentParser()
p.add_argument("task",choices=['sim','area'])
p.add_argument("build",type=Path)
p.add_argument("--capture",type=Path);p.add_argument("--arena",type=Path)
args=p.parse_args()
out=args.build.resolve();out.mkdir(exist_ok=True,parents=True)
def sha(f): return hashlib.sha256(f.read_bytes()).hexdigest()
def dump(n,obj): (out/n).write_text(json.dumps(obj,indent=2,sort_keys=True)+'\n')
def source_hashes():
    return {str(f.relative_to(design.parent)):sha(f) for f in [*src,*sorted(hardfloat.glob('*.vi'))]}
if args.task=='sim':
    if not args.capture or not args.arena: p.error("sim requires --capture and --arena")
    run(["python3",design/'tb/fixture.py',args.capture.resolve(),args.arena.resolve(),out],out)
    results=[]; negatives=[]; top='gemma_prefill_pair_tb'
    for pair in [0,1]:
        sim=out/f"sim{pair}"
        run(["iverilog","-g2012","-I",hardfloat,"-s",top,f"-P{top}.PAIR={pair}","-o",sim,
             design/f'tb/{top}.sv',*src],out)
        for mode in [0,1]:
            raw=run(["vvp",sim,f"+mode={mode}"],out)
            line=next(l for l in raw.splitlines() if l.startswith('PASS '))
            row={k:int(v) for k,v in re.findall(r'(\w+)=(\d+)',line)}
            assert row['pair']==pair and row['mode']==mode
            read_time=row['requests']+row['req_stalls']+row['source_stalls']+row['act_beats']+row['weight_beats']
            write_time=row['output_beats']+row['sink_stalls']
            assert read_time+write_time+row['compute_cycles']==row['cycles']
            row.update(read_service=read_time,write_service=write_time,
                       ideal_overlap_floor=max(read_time,write_time,row['compute_cycles']))
            results.append(row)
        for m in [1,2]:
            raw=run(["vvp",sim,f"+mutant={m}"],out,1)
            line=next(l for l in raw.splitlines() if 'native F32 mismatch' in l)
            negatives.append({'pair':pair,'mutation':['weight-byte corruption','wrong-position oracle'][m-1],
                              'first_error':re.search(r'pos=\d+ group=\d+',line).group(),
                              'failed_comparison_sha256':hashlib.sha256(line.split('native F32 mismatch ')[1].encode()).hexdigest()})
    dump('simulation.json',{'iverilog':run(['iverilog','-V'],out).splitlines()[0], 'source_sha256':source_hashes(),
                            'results':results,'falsification':negatives, 'fixture_binding_file_sha256':sha(out/'binding.json')})
else:
    areas=[]
    for pair in [0,1]:
        log=out/f'map{pair}.log'; stat=out/f'map{pair}.json'
        script=out/f'map{pair}.ys'
        script.write_text('read_verilog -sv -I'+str(hardfloat)+' '+' '.join(map(str,src))+
                          f'\nchparam -set PAIR {pair} gemma_prefill_pair\nsynth_xilinx -family xcup -top gemma_prefill_pair -flatten -noiopad\ntee -o {stat} stat -json\n')
        run(['yosys','-ql',log,'-s',script],out)
        cells=json.loads(stat.read_text())['design']['num_cells_by_type']
        areas.append({'pair':pair,'cells':cells,'logic_LUT':sum(cells.get('LUT'+str(i),0) for i in range(1,7)),
                      'FF':sum(cells.get(t,0) for t in ['FDRE','FDSE','FDCE','FDPE'])})
    dump('area.json',{'tool':run(['yosys','-V'],out).strip(),'map':'synth_xilinx -family xcup -flatten -noiopad',
                      'source_sha256':source_hashes(),'results':areas})
