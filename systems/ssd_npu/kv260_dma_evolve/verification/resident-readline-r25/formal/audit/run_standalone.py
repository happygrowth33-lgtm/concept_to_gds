"""Run the supplied width-accurate directed tests on unmodified archived RTL."""
from pathlib import Path
import subprocess,tempfile,json,sys
audit=Path(__file__).resolve().parent
root=Path(sys.argv[1]).resolve()
records=[]
with tempfile.TemporaryDirectory() as d:
    tmp=Path(d)
    for name,rtl,args in [('coalescer',root/'hp0-transport/write-coalescer/gemma_write_coalescer.v',[]),
                          ('bridge',root/'dual-clock-head200/gemma_head_cdc_bridge.v',['+SYS=4','+HEAD=3']),
                          ('bridge',root/'dual-clock-head200/gemma_head_cdc_bridge.v',['+SYS=3','+HEAD=5'])]:
        exe=tmp/name
        src=rtl
        if name=='coalescer':
            # The module is Verilog. Its internal "extends" identifier is reserved in SystemVerilog.
            src=tmp/'v2005.v'
            src.write_text(chr(96)+'begin_keywords "1364-2005"\n'+chr(96)+'include "'+str(rtl)+'"\n'+chr(96)+'end_keywords\n')
        subprocess.run(['iverilog','-g2012','-s',name+'_tb','-o',exe,src,audit/(name+'_tb.sv')],check=True)
        r=subprocess.run(['vvp',exe,*args],text=True,capture_output=True)
        if r.returncode:
            raise RuntimeError(r.stdout)
        records.append({'test':name,'args':args,'observations':[l for l in r.stdout.splitlines() if l.startswith(('OBSERVED','PASS'))]})
Path(sys.argv[2]).write_text(json.dumps(records,indent=2)+'\n')
