"""Offline tests only: run with RECIPE ARCHIVE KHH2_IMG04_BUILD NEW_EVIDENCE."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import experiment as e

def main(recipe, archive, comparator, out):
    out.mkdir(parents=True)
    pin=e.digest((recipe/'SHA256SUMS').read_bytes())
    rtl=sorted((recipe/'stage/rtl').iterdir())
    command='read_verilog -defer -sv -DGQA_FOLDED_EXP -DGQA_OUTPUT_LOOKAHEAD -I../include '+ ' '.join(f'"{p}"' for p in rtl)
    command+=' "'+str(recipe/'head_ooc.sv')+'"; hierarchy -check -top head_ooc'
    for count,selection in [(1,'head_ooc/t:gemma_resident_head'),(4,'gemma_resident_head/c:port*.reader'),
                            (4,'gemma_resident_head/c:port*.lane'),(1,'gemma_resident_head/c:pairs'),
                            (1,'gemma_resident_head/c:dense'),(1,'*ffn_gelu_compact*/m:groups'),(1,'*ffn_gelu_compact*/m:shapes')]:
        command+=f'; select -assert-count {count} {selection}'
    command+='; tee -o "'+str(out/'linked-modules.txt')+'" ls'
    with (out/'elaboration.log').open('w') as log:
        subprocess.run(['yosys','-Q','-p',command],stdout=log,stderr=subprocess.STDOUT,cwd=recipe/'stage/memory',check=True)
    subprocess.run(['bash','-n',recipe/'run.sh'],check=True)
    tcl='foreach f $argv {set h [open $f];set s [read $h];close $h;if {![info complete $s]} {error $f}}'
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td).resolve()
        (tmp/'check.tcl').write_text(tcl)
        subprocess.run(['tclsh',tmp/'check.tcl',recipe/'route.tcl',*recipe.glob('*.xdc')],check=True)
        for period in e.PERIODS:
            trial=tmp/period;trial.mkdir()
            subprocess.run(['tclsh',e.HERE/'tcl-flow-test.tcl',recipe,period],cwd=trial,capture_output=True,check=True)
            e.need(all((trial/f).is_file() for f in e.ARTIFACTS),'missing Tcl result argument: '+period)
        second=tmp/'recipe'
        e.need(e.prepare(archive,second)==pin,'second freeze differs')
        # Real Linux launcher checks rejected material before calling a Vivado shim.
        bin_dir=tmp/'bin';bin_dir.mkdir()
        marker=tmp/'vivado-called'
        shim=bin_dir/'vivado';shim.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 99\n');shim.chmod(0o755)
        env=dict(os.environ,PATH=str(bin_dir)+':'+os.environ['PATH'])
        def reject(f,changed):
            original=f.read_bytes() if f.exists() else None
            if changed is None:f.unlink()
            else:f.write_bytes(changed)
            refused=subprocess.run(['bash',second/'run.sh',pin,tmp/'results'],env=env,capture_output=True)
            e.need(refused.returncode!=0 and not marker.exists() and not (tmp/'results').exists(),'mutation reached Vivado')
            if original is None:f.unlink()
            else:f.write_bytes(original)
        head=next((second/'stage/rtl').glob('*gemma_resident_head.sv'))
        reject(head,None)
        reject(head,head.read_bytes().replace(b'BODY_PORTS=4',b'BODY_PORTS=1'))
        reject(second/'boundary-5.000.xdc',b'create_clock -period 8 [get_ports clk]\n')
        reject(second/'boundary-8.000.xdc',None)
        reject(second/'stage/memory/gelu_shapes.hex',b'0\n')
        reject(second/'stage/rtl/stale.sv',b'module stale; endmodule\n')
        wrong=tmp/'wrong.tar';wrong.write_bytes(archive.read_bytes()+b'X')
        try:e.prepare(wrong,tmp/'wrong')
        except ValueError as err:e.need('wrong img03 archive' in str(err),'wrong rejection')
        else:raise ValueError('wrong archive accepted')
    # Cross-check KHH2 report, source and programming bytes against the archived lineage.
    sha=lambda p:e.digest(p.read_bytes())
    image=comparator/'out'
    commit=(comparator/'source-commit').read_text().strip()
    e.need(commit=='48451ded003bbdc7add0c57da73cc4fc79a352b5','unknown KHH2 source')
    e.need(sha(comparator/'source.tar')=='aa21864c49c4f749557ef49290bb182d9ee7e6ad8ea2c2f4e7ebeec866f287aa','KHH2 source archive')
    import tarfile
    with tarfile.open(comparator/'source.tar') as tf:
        count=0
        for m in tf:
            if m.isfile() and not Path(m.name).name.startswith('._'):
                subdir='kv260_hp_head4' if m.name.startswith('rtl/') else 'kv260_hp_bench'
                frozen=subprocess.check_output(['git','show',f'{commit}:designs/{subdir}/{m.name}'],cwd=e.HERE)
                e.need(tf.extractfile(m).read()==frozen,'KHH2 source blob: '+m.name)
                count+=1
    e.need(count==9,'KHH2 input count')
    e.require_sums(image,'payload.sha256',['image.bit','image.bit.bin'])
    expect={'image.bit.bin':'baccdc8b192613ff22e19d579073371e015ceebf1e1f1e844b13ecd6c9990c9d',
            'image.bit':'25b6551045b474adfd87aa28706ab425a15456055e9222e46b9c1a574edd5030',
            'routed.dcp':'42638f796aaf8e2834c4999b9ca3e686a0160fdfcb2265a8a11c1f5ba050066d'}
    e.need(all(sha(image/k)==v for k,v in expect.items()),'KHH2 origin mismatch')
    official={'route.rpt':'1fb0502041aa6174f6810e947b7fd93de99f97734e99260352a79b5b0c498921',
              'timing.rpt':'a6497ecf69000c564694d14665ab7edb34a40013cb90588cb45b50c58a163046',
              'utilization.rpt':'0b1c49917a98dcead6074e5b4e2f258ab3f5f3705ba9c67476048cb3daef1d53'}
    e.need(all(sha(image/n)==v for n,v in official.items()),'KHH2 report differs from archived img04 release')
    baseline={'scope':'independent full KHH2 img04 project, different datapath and integration',
              'commit':commit,'verified_git_source_files':count,'source_archive_sha256':sha(comparator/'source.tar'),
              'physical_sha256':expect,'routed_nets':e.route(image/'route.rpt'),
              'timing':e.summary(image/'timing.rpt'),'whole_design':e.usage(image/'utilization.rpt'),
              'report_sha256':{n:sha(image/n) for n in ('route.rpt','timing.rpt','utilization.rpt')}}
    # These are parsing fixtures for fail-closed collection, never physical experiment results.
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        for period in e.PERIODS:
            d=root/period;d.mkdir()
            for f in e.ARTIFACTS:(d/f).write_text('test fixture\n')
            for f in ('timing.rpt','route.rpt','utilization.rpt'):shutil.copyfile(image/f,d/f)
            shutil.copyfile(image/'utilization.rpt',d/'head-utilization.rpt')
            (d/'coverage.rpt').write_text('\n'.join('checking '+x+' (0)' for x in sorted(e.COVERAGE)))
            (d/'vivado.log').write_text(f'HEAD_OOC_DONE xck26-sfvc784-2LV-c {period} 0\n')
            (d/'paths.tsv').write_text('scope\tdelay\tslack_ns\tstart\tend\n'+''.join(
                f'{s}\t{t}\t{baseline["timing"][k]}\tQ_test\tD_test\n' for s in e.SCOPE
                for t,k in [('max','setup_slack_ns'),('min','hold_slack_ns')]))
            (d/'reports.sha256').write_text(e.sums(d,e.ARTIFACTS));(d/'recipe.sha256').write_text(pin+'\n')
        e.need(len(e.collect(recipe,root,pin)['points_ns'])==3,'synthetic parser coverage')
        d=root/e.PERIODS[0]
        for f,old,new,needle in [('coverage.rpt','unconstrained_internal_endpoints (0)','unconstrained_internal_endpoints (2)','unconstrained'),
                                 ('paths.tsv','head_to_head\tmin','head_to_head\tmax','duplicate'),
                                 ('route.rpt','routing errors.......... :           0','routing errors.......... :           1','routing incomplete')]:
            orig=(d/f).read_text()
            e.need(old in orig,'invalid parser test '+f)
            (d/f).write_text(orig.replace(old,new));(d/'reports.sha256').write_text(e.sums(d,e.ARTIFACTS))
            try:e.collect(recipe,root,pin)
            except ValueError as err:e.need(needle in str(err),'wrong parser rejection: '+str(err))
            else:raise ValueError('invalid physical result accepted')
            (d/f).write_text(orig);(d/'reports.sha256').write_text(e.sums(d,e.ARTIFACTS))
    result={'state':'offline-preflight-pass; resident Vivado sweep unexecuted','recipe_sha256':pin,
            'archive_sha256':e.ARCHIVE,'fresh_preparations_equal':True,
            'source_checks':['four elaborated readers and lanes','real body writer','FFN pairs','compact GELU'],
            'negative_checks':['wrong archive','missing head','wrong body-port default','stale XDC period','missing XDC',
                               'bad ROM','extra globbed RTL','unconstrained endpoints','duplicate path group','bad routing'],
            'khh2_comparator':baseline}
    (out/'preflight.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))

if __name__=='__main__':
    main(*(Path(x).resolve() for x in sys.argv[1:]))
