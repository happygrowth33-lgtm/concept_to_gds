"""Matched standalone exact dot versus two-context exact dot with the same Yosys options."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

here = Path(__file__).resolve().parent
native = here.parents[1] / 'designs/gemma_q8_exact/rtl'
hardfloat = native / 'hardfloat'
out = Path(sys.argv[1]).resolve()
out.mkdir()
points = {}
for top, source in [('gemma_q8_exact',native/'gemma_q8_exact.sv'),
                    ('op16_context_dot',here/'op16_context_dot.sv')]:
    command = (f'read_verilog -sv -I"{hardfloat}" {hardfloat}/*.v "{source}"; '
               f'synth_xilinx -family xcup -flatten -noiopad -noclkbuf -top {top}; '
               f'tee -o "{out/top}.json" stat -json')
    with (out/(top+'.log')).open('w') as log:
        subprocess.run(['nice','-n','18','yosys','-Q','-p',command],stdout=log,stderr=subprocess.STDOUT,check=True)
    report=json.loads((out/(top+'.json')).read_text())
    cells=report['design']['num_cells_by_type']
    points[top]={'source_sha256':sha(source),'yosys':report['creator'],
                 'raw_lut1_6':sum(cells.get('LUT'+str(i),0) for i in range(1,7)),
                 'ff':sum(v for k,v in cells.items() if k.startswith('FD')),
                 'dsp48e2':cells.get('DSP48E2',0),'ramb18e2':cells.get('RAMB18E2',0),
                 'ramb36e2':cells.get('RAMB36E2',0)}
    print(top,points[top],flush=True)
receipt={'scope':'one standalone arithmetic pipeline per point with all inputs live; excludes transport, activation storage, result writers, clock, route and shell',
         'common_hardfloat_sha256':{p.name:sha(p) for p in sorted(hardfloat.iterdir()) if p.is_file()},
         'options':'synth_xilinx -family xcup -flatten -noiopad -noclkbuf -top TOP','points':points}
(out/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
