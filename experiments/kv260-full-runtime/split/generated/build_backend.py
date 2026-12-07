"""Overlay the single CPU projection TU and relink qualified upstream objects without modifying them."""
from pathlib import Path
import json,shlex,shutil,subprocess,sys
here=Path(__file__).resolve().parent
base=Path(sys.argv[1]).resolve();out=Path(sys.argv[2]).resolve();out.mkdir(parents=True,exist_ok=True)
mac=sys.platform=='darwin'; orig=base if mac else Path('/var/tmp/kv260-khh-host/run')
tree=base/('llama' if mac else 'src')
src=tree/'ggml/src/ggml-cpu/ggml-cpu.c';tu=out/src.name;obj=out/'full.o'
s=src.read_text();needle='#include "pfl_cpu.inc"'; assert s.count(needle)==1
s=s.replace(needle,needle+'\n#include "projection_hook.inc"')
needle='    if (pfl_matmul(params, dst)) return;';assert s.count(needle)==1
s=s.replace(needle,'    if (fc_matmul(params, dst)) return;\n'+needle)
tu.write_text(s)
for name in ['projection_hook.inc','projection_iface.h','fixed_model.h','sample_oracle.h']:shutil.copyfile(here/name,out/name)
build=base/'build';target='libggml-cpu.'+('dylib' if mac else 'so')
item,=[i for i in json.loads((build/'compile_commands.json').read_text()) if i['file'].endswith('ggml-cpu/ggml-cpu.c')]
argv=shlex.split(item['command'].replace(str(orig),str(base)))
oldobj=argv[argv.index('-o')+1];argv[argv.index('-o')+1]=str(obj);argv[argv.index('-c')+1]=str(tu)
argv.insert(1,'-I'+str(src.parent));subprocess.run(argv,cwd=build,check=True)
link=subprocess.check_output(['ninja','-t','commands','bin/'+target],cwd=orig/'build',text=True).splitlines()[-1]
assert link.count(oldobj)==1
subprocess.run(link.replace(str(orig),str(base)).replace(oldobj,str(obj)).replace('-o bin/'+target,'-o '+str(out/target)),shell=True,cwd=build,check=True)
