"""Freeze reproducible native board sources from Git objects; no Vivado or board calls."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from board_ports import bd_expected,generate

HERE=Path(__file__).resolve().parent
SOURCE='HEAD'
# The release must descend from the four-port full top, its fault/restart test and the RoPE fusion fix.
BASELINE=('d2d2de6206ab0c80317859ce0086b3d8084c4f0b','a8a9bfab36047e2c869926feef321abc327a198f',
    '3f98cc6782ba7468b1ee9bbbc9ef5c0137dcf06e')
ROPE_FIX=BASELINE[2]
PACKAGING='designs/gemma_decoder/fpga/kv260'
STAGED=('build.sh','build.tcl','bd.tcl','ports.tcl','package.sh','resident.dts','verify_wrapper.py','resource.py','run-lima.sh')
# sha256 of the 65,536-entry binary16 GELU table read from the board libggml-cpu (A53 ROM receipt).
BOARD_GELU='2c59cff819adb2a2d0caeba2eae534dd0b47ee1e3dc2511916671901b3c72ac1'
PINNED={'deck.hex':'c71d25822c35f940976d87d25ef349f394ca938bb8b294bbbe7fcd4b412dbdf9',
    'gelu_groups.hex':'c90dc242db4e559bb159e45ea4c39f273cb52ff9401ad13903e841484804c79e',
    'gelu_shapes.hex':'ae95bcb3e59c2718f22af421c40f529ef506b4992ffac3bc751dd20e4929a4d0'}
DATA='32b3c76db9a4e6a30a51edea36fcd52756061517:experiments/kv260-full-runtime/manifest.json'
DIRECTORIES=['gemma_decoder','gemma_tensor_move','gemma_vector_ops','gemma_q8_exact','gemma_gqa_attention',
    'kv_exp_neg_f32','kv_exp_neg_f32_folded','gemma_fused_ffn','gemma_format_endpoint','gemma_attention_endpoint',
    'gemma_exact_ffn','gemma_resident_head','kv260_live_prefill']
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def git(*args):return subprocess.check_output(['git',*args],cwd=HERE.parents[3])
def check_gelu(full,groups,shapes):
    """The compact ROM pair must expand to the board table at every address the bridge can reach."""
    if sha(full)!=BOARD_GELU:raise ValueError('GELU table is not the board library table')
    table=[int(x,16) for x in full.read_text().split()]
    group=[int(x,16) for x in groups.read_text().split()]
    shape=[int(x,16) for x in shapes.read_text().split()]
    if (len(table),len(group),len(shape))!=(65536,4674,512):raise ValueError('GELU ROM depth')
    reached=0
    for address in range(65536):
        if address&0x7fff>0x4900:continue
        g=group[((address>>3)&0xfff)+(2337 if address>>15 else 0)]
        delta=(shape[g>>16]>>(9*(address&7)))&0x1ff
        if (g+delta-(512 if delta&256 else 0))&0xffff!=table[address]:
            raise ValueError(f'compact GELU ROM differs from the board table at {address:#06x}')
        reached+=1
    if reached!=37378:raise ValueError('GELU reachable address count')
    return reached
def check_closure(out):
    """Every include, memory image and module name resolves inside the package by relative name."""
    import re
    modules={};loads=set()
    for p in sorted((out/'rtl').iterdir()):
        text=re.sub(r'/\*.*?\*/|//[^\n]*','',p.read_text(),flags=re.S)
        # Proof-only text is never compiled: the build defines neither FORMAL nor SYNTHESIS-specific macros.
        text=re.sub(r'`ifdef\s+FORMAL\b.*?`endif','',text,flags=re.S)
        for name in re.findall(r'`include\s+"([^"]+)"',text):
            if '/' in name or not (out/'include'/name).is_file():raise ValueError(f'{p.name}: unresolved include {name}')
        for name in re.findall(r'^\s*(?:module|macromodule)\s+([A-Za-z_]\w*)',text,flags=re.M):
            if name in modules:raise ValueError(f'module {name} defined in {modules[name]} and {p.name}')
            modules[name]=p.name
        loads.update(re.findall(r'_FILE\s*=\s*"([^"]+)"',text))
    for p in sorted((out/'include').iterdir()):
        for name in re.findall(r'`include\s+"([^"]+)"',p.read_text()):
            if '/' in name or not (out/'include'/name).is_file():raise ValueError(f'{p.name}: unresolved include {name}')
    # gelu.hex is the default of the uncompressed variant, which every instance in this top disables.
    if loads!={'deck.hex','gelu_groups.hex','gelu_shapes.hex','gelu.hex'}:raise ValueError(f'memory images {sorted(loads)}')
    if {p.name for p in (out/'memory').iterdir()}!=set(PINNED):raise ValueError('staged memory images')
    for name in ('gemma_decoder_kv260','gemma_resident_top'):
        if name not in modules:raise ValueError('missing module '+name)
    if 'gemma_resident_wrapper' in modules:raise ValueError('the PS wrapper must come from Vivado')
    return modules
def prepare(out,source):
    checked=git('rev-parse',source+'^{commit}').decode().strip()
    for base in BASELINE:
        if subprocess.run(['git','merge-base','--is-ancestor',base,checked],cwd=HERE.parents[3]).returncode:
            raise ValueError(f'{checked} does not contain baseline {base}')
    engine='designs/gemma_vector_ops/rtl/gemma_vector_ops.sv'
    if git('rev-parse',f'{checked}:{engine}')!=git('rev-parse',f'{ROPE_FIX}:{engine}'):
        raise ValueError('vector engine differs from the proven RoPE fusion')
    for n in STAGED+('freeze.py','board_ports.py','smoke.py'):
        if git('show',f'{checked}:{PACKAGING}/{n}')!=(HERE/n).read_bytes():
            raise ValueError(f'{n} differs from {checked}; commit the packaging before freezing')
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp).resolve()
        files=['designs/'+d+'/rtl' for d in DIRECTORIES]+['designs/gemma_decoder/'+n for n in
            ('prepare_system.py','prepare_gqa.py','compile_program.py')]
        with zipfile.ZipFile(io.BytesIO(git('archive','--format=zip',checked,*files))) as archive:
            archive.extractall(work)
        m=work/'model-manifest.json';m.write_bytes(git('show',DATA))
        if sha(m)!='3daa25c4dca39c8abff26636fba85396d2018e3b2a5a72d1e50192546d7e7756':
            raise ValueError('pinned tensor manifest bytes')
        gen=work/'generated'
        subprocess.run([sys.executable,str(work/'designs/gemma_decoder/prepare_system.py'),str(m),str(gen)],check=True)
        j=json.loads((gen/'source-manifest.json').read_text())
        if (j['source_top'],j['op_mask'],j['defines'])!=('gemma_decoder_kv260','0x00035ffe',
            ['GQA_FOLDED_EXP','GQA_OUTPUT_LOOKAHEAD']):raise ValueError('unexpected native execution profile')
        fused=work/'designs/gemma_fused_ffn/rtl'
        reached=check_gelu(fused/'gelu.hex',gen/'gelu_groups.hex',gen/'gelu_shapes.hex')
        if 'mulAddRecFN' not in (work/engine).read_text() or \
            str(work/'designs/gemma_vector_ops/rtl/hardfloat/mulAddRecFN.v') not in j['compile_files']:
            raise ValueError('fused RoPE multiply-add is not compiled')
        includes={};mapping={}
        for n,digest in j['hashes'].items():
            p=Path(n)
            if sha(p)!=digest:raise ValueError('source receipt mismatch: '+p.name)
        for i,n in enumerate(j['compile_files']):
            p=Path(n);target=out/'rtl'/f'{i:03d}_{p.name}';shutil.copyfile(p,target)
            mapping[str(target.relative_to(out))]=str(p.relative_to(work))
        for n in j['hashes']:
            p=Path(n)
            if p.suffix not in ('.vi','.vh','.svh'): continue
            if p.name in includes and includes[p.name]!=sha(p):raise ValueError('ambiguous include '+p.name)
            includes[p.name]=sha(p);shutil.copyfile(p,out/'include'/p.name)
        for name in ('deck.hex','gelu_groups.hex','gelu_shapes.hex'):
            shutil.copyfile(gen/name,out/'memory'/name)
        shutil.copyfile(gen/'deck.json',out/'deck.json')
        if len((gen/'deck.hex').read_text().splitlines())!=546 or "32'h01080007" not in (gen/'deck.vh').read_text():
            raise ValueError('incorrect native instruction ROM')
        for name,digest in PINNED.items():
            if sha(out/'memory'/name)!=digest:raise ValueError('ROM differs from the pinned image: '+name)
        receipt={'source_commit':checked,'baseline_commits':list(BASELINE),
            'rope':{'fix_commit':ROPE_FIX,'engine':engine,'engine_sha256':sha(work/engine),
                'table':'DDR arena ROPE (base register 0x34), written by the host; no table is built into the PL'},
            'gelu':{'board_table_sha256':BOARD_GELU,'reachable_addresses_equal':reached,
                'compact_rom':['gelu_groups.hex','gelu_shapes.hex']},
            'include_files':{n:includes[n] for n in sorted(includes)},'model_manifest_object':DATA,'model_manifest_sha256':sha(m),
            'top':j['source_top'],'defines':j['defines'],'profile':'0x01080007','op_mask':j['op_mask'],
            'compiled_sources':mapping,'rom_words':546,'rom_files':{p.name:sha(p) for p in (out/'memory').iterdir()}}
        (out/'source-manifest.json').write_text(json.dumps(receipt,indent=2)+'\n')
        return str(work)
def main():
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path)
    parser.add_argument('--source',default=SOURCE)
    args=parser.parse_args();out=args.directory.resolve();out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists() or out.with_suffix('.tar').exists():raise FileExistsError(out)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage=Path(tmp)/'stage'
        for n in ('rtl','include','memory'):(stage/n).mkdir(parents=True,exist_ok=True)
        scratch=prepare(stage,args.source)
        generate(stage/'rtl/gemma_resident_top.v')
        check_closure(stage)
        (stage/'board-ports.json').write_text(json.dumps(bd_expected(),indent=2)+'\n')
        (stage/'board-ports.txt').write_text(''.join(f'{n} {io} {w}\n' for n,(io,w) in bd_expected().items()))
        for n in STAGED:
            shutil.copyfile(HERE/n,stage/n)
        members=sorted(p for p in stage.rglob('*') if p.is_file())
        for p in members:
            # The package is relocatable: no path of this machine may leak into it.
            if any(x.encode() in p.read_bytes() for x in (scratch,str(HERE.parents[3]),str(Path.home()))):
                raise ValueError(f'{p.relative_to(stage)} embeds a local path')
        (stage/'SHA256SUMS').write_text(''.join(f'{sha(p)}  {p.relative_to(stage)}\n' for p in members))
        archive=Path(tmp)/'source.tar'
        with tarfile.open(archive,'w',format=tarfile.USTAR_FORMAT) as t:
            for p in sorted(p for p in stage.rglob('*') if p.is_file()):
                info=t.gettarinfo(str(p),str(p.relative_to(stage)))
                info.uid=info.gid=info.mtime=0;info.uname=info.gname=''
                info.mode=0o755 if p.suffix=='.sh' else 0o644
                with p.open('rb') as f:t.addfile(info,f)
        stage.rename(out);archive.rename(out.with_suffix('.tar'))
    print(out,sha(out.with_suffix('.tar')))
if __name__=='__main__':main()
