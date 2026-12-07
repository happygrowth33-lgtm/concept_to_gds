"""Merge known KHH2 backend and one collective projection dispatch into a fresh CPU ELF."""
from pathlib import Path
import argparse,subprocess,sys,shutil
p=argparse.ArgumentParser();p.add_argument('khh2',type=Path);p.add_argument('out',type=Path)
args=p.parse_args();here=Path(__file__).resolve().parent.parent
root=args.khh2.resolve();out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
src=(here/'projection_hook.inc').read_text().replace('static int fc_matmul(','''typedef int (*fc_four_fn)(const char*,const uint8_t*,const uint8_t*,unsigned,unsigned,unsigned,int64_t*,struct fc_stats*);
static int fc_matmul(''')
src=src.replace('    if (!model && strcmp(mode,"prg"))','    const int collective=!strcmp(mode,"body4");\n    if (!model && !collective && strcmp(mode,"prg"))')
src=src.replace('khh1_delegated_check_head_counters','khh2_delegated_check_head_counters').replace('khh1_required','khh2_required')
src=src.replace('    if(!model && !submit) fc_abort','    fc_four_fn four=collective?(fc_four_fn)dlsym(RTLD_DEFAULT,"fc_submit_body4"):NULL;\n    if(collective && !four)fc_abort("collective_provider_missing");\n    if(!model && !collective && !submit) fc_abort')
src=src.replace('    for(int t0=0;t0<B;t0+=8){','    const int tile=collective?1:8;\n    for(int t0=0;t0<B;t0+=tile){').replace('int bt=B-t0<8?B-t0:8;', 'int bt=B-t0<tile?B-t0:tile;')
src=src.replace('if(submit(weight,fc_act,blocks,rows,bt,fc_scores,&st) || st.flags ||','int rc=collective?four(w->name,weight,fc_act,blocks,rows,bt,fc_scores,&st):submit(weight,fc_act,blocks,rows,bt,fc_scores,&st);\n                if(rc || st.flags ||')
src=src.replace('model?"software_q40":"physical_prg"','model?"software_q40":collective?"physical_body4":"physical_prg"').replace('((B+7)/8)','((B+tile-1)/tile)')
(out/'projection_hook.inc').write_text(src)
for n in ['fixed_model.h','sample_oracle.h','projection_iface.h']:shutil.copyfile(here/n,out/n)
s=(here/'build_backend.py').read_text()
start=s.index("s=src.read_text();needle=");end=s.index('tu.write_text(s)',start)
s=s[:start]+'''s=src.read_text()
needle='#include "khh_cpu.inc"'
assert s.count(needle)==1
s=s.replace(needle,needle+'\\n#include "projection_hook.inc"')
i=s.index('    const struct ggml_tensor * src0 = dst->src[0];',s.index('void ggml_compute_forward_mul_mat('))
s=s[:i]+'    if (fc_matmul(params, dst)) return;\\n'+s[i:]
'''+s[end:]
s=s.replace("for name in ['projection_hook.inc','projection_iface.h','fixed_model.h','sample_oracle.h']:shutil.copyfile(here/name,out/name)",'')
helper=out/'overlay-build.py';helper.write_text(s)
subprocess.run([sys.executable,helper,root,out],check=True)
