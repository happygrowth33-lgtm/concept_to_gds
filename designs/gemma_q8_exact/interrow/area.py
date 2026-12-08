#!/usr/bin/env python3
"""Serial same-scope Yosys XCUP mapping of the isolated shared arithmetic unit."""
import argparse
import json
import os
import subprocess
from pathlib import Path
from bench import BASE,D,gitfile,measured_specialization
def run(out):
    os.setpriority(os.PRIO_PROCESS,0,20);out.mkdir()
    hf=D/"gemma_q8_exact/rtl/hardfloat";base=out/"base.sv";base.write_bytes(gitfile(BASE,"designs/gemma_q8_exact/rtl/gemma_q8_exact.sv"))
    active=out/'gemma_q8_exact.sv'
    active.write_text(measured_specialization((D/'gemma_q8_exact/rtl/gemma_q8_exact.sv').read_text()))
    rows={}
    for tag,src in [('base',base),('overlap',active)]:
        def q(p):return '"'+str(p)+'"'
        names=[src,*sorted(hf.glob('*.v'))]
        script=out/(tag+'.ys')
        script.write_text('read_verilog -sv -I'+str(hf)+' '+' '.join(map(q,names))+'\n'
                          +'synth_xilinx -family xcup -flatten -noiopad -noclkbuf -top gemma_q8_exact\n'
                          +'tee -o '+str(out/(tag+'.json'))+' stat -json\n')
        with (out/(tag+'.log')).open('w') as log:
            subprocess.run(["yosys","-Q","-T","-s",script],stdout=log,stderr=subprocess.STDOUT,check=True)
        cells=json.loads((out/(tag+'.json')).read_text())['design']['num_cells_by_type']
        rows[tag]={'LUT1_6':sum(cells.get('LUT'+str(n),0) for n in range(1,7)),
                   'FF':sum(v for k,v in cells.items() if k.startswith('FD')),'DSP48E2':cells.get('DSP48E2',0),'CARRY4':cells.get('CARRY4',0)}
        print(tag,rows[tag],flush=True)
    (out/'area.json').write_text(json.dumps(rows,indent=2)+'\n')
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('out',type=Path)
    run(ap.parse_args().out.resolve())
