"""Emit an independent, locally pinned optional full-request host binary set."""
import argparse
import json
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
from pair import ARCHIVE,BASES,FAST,HERE,check,sha,write


def token_args(tokens):
    tokens=list(tokens)
    for i,t in enumerate(tokens):
        if t.startswith('-I') and '/verilator/' in t:
            tokens[i]='-I$VERILATOR_ROOT/'+t.split('/share/verilator/')[-1]
        elif t.startswith('/'):
            tokens[i]='$SOURCE/'+Path(t).name
    return tokens


def release(run03,build,dest):
    dest.mkdir()
    info=dict(name='run03-host-o1-v1',purpose='Explicit host-only alternative for separately recorded subsequent full requests',
              system=platform.system()+' '+platform.machine(),clang=subprocess.check_output(['c++','--version'],text=True).splitlines()[0],
              verilator=subprocess.check_output(['verilator','--version'],text=True).strip(),qualification='bounded native body and full vocabulary LM',arms={})
    for arm in ('scalar','tier1'):
        stage=run03/arm;orig=json.loads((stage/'binary.json').read_text());work=build/arm
        pair=json.loads((work/'result.json').read_text());old,new=pair['runs']
        check(old['mode']=='O2' and new['mode']=='O1' and old['axi_handshakes_sha256']==new['axi_handshakes_sha256'] and
              old['end_cycle']==new['end_cycle'] and old['cpu_s']>new['cpu_s'] and old['token']==new['token']==2,'unqualified pair')
        artifact=dest/f'run03-{arm}-host-o1';shutil.copy2(work/'full-diagnostic-o1',artifact)
        check(sha(artifact)==pair['full_candidate_sha256'] and sha(stage/'obj/Vobserved_decoder')==orig['binary_sha256'],'host binary')
        cmd=next(shlex.split(l) for l in (stage/'compile.log').read_text().splitlines() if l.startswith('c++ ') and ' -o '+FAST+' ' in l)
        check([a for a in cmd if a.startswith('-O')]==['-Os','-O2'],'original compiler settings')
        cmd[cmd.index('-O2')]='-O1'
        entry=dict(executable=artifact.name,sha256=sha(artifact),original_sha256=orig['binary_sha256'],
                   base_model_archive_sha256=BASES[arm],model_archive_sha256=pair['candidate_archive'],
                   original_harness_object_sha256=sha(stage/'obj/ffn_system.o'),full_ROM_sha256=orig['rom_sha256'],
                   hdls_and_stage_sha256=sha(stage/'binary.json'),generated_source_pins_sha256=sha(HERE/'inputs.json'),
                   diagnostic_result_sha256=sha(work/'result.json'),recompiled_generated_object=FAST,host_compile_argv=token_args(cmd),
                   canonical_full_requests_completed_with_alternative=0)
        info['arms'][arm]=entry
    write(dest/'release.json',info)
    (dest/'SHA256SUMS').write_text(''.join(f'{sha(p)}  {p.name}\n' for p in sorted(dest.iterdir())))
    print(dest/'release.json')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('run03','build','dest'):p.add_argument(k,type=Path)
    a=p.parse_args();release(a.run03.resolve(),a.build.resolve(),a.dest.resolve())
