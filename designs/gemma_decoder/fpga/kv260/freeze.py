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
# The release must descend from the four-port full top, its fault/restart test, the RoPE fusion fix,
# the four-port in-place FFN and the merge that joins the last two.
BASELINE=('d2d2de6206ab0c80317859ce0086b3d8084c4f0b','a8a9bfab36047e2c869926feef321abc327a198f',
    '3f98cc6782ba7468b1ee9bbbc9ef5c0137dcf06e','361f3f673f42620a0be78776921d2fc57393ff0e',
    '45165b397e5f185daa53e842737ba80e8979da01')
M4='29b79f25c8cfccabf56875ad9622e35e278cac34'
PHYSICAL_BASE='2cf813b7e2a0ae2dcc7f9c56e6829942937b95b7'
READLINE='692b0fa99a6774530a119c5d3be207e87f4090b2'
PREVIOUS_PHYSICAL='cddbf3d8994523d876bcf92058f8ebfe21b98a84'
BASELINE += (M4, PHYSICAL_BASE, READLINE, PREVIOUS_PHYSICAL)
ROPE_FIX=BASELINE[2]
MATRIX=1392640
SHARD=MATRIX//4
ARENAS=[106536960,223744,178257920,90112,108527616,4194304,16]
GATE='designs/gemma_decoder/tb/ffn4/ffn_source_gate.py'
PACKAGING='designs/gemma_decoder/fpga/kv260'
STAGED=('build.sh','build.tcl','bd.tcl','ports.tcl','package.sh','resident.dts','verify_wrapper.py','resource.py','run-lima.sh','origin-sha256.sh','queue-m4.sh')
# sha256 of the 65,536-entry binary16 GELU table read from the board libggml-cpu (A53 ROM receipt).
BOARD_GELU='2c59cff819adb2a2d0caeba2eae534dd0b47ee1e3dc2511916671901b3c72ac1'
PINNED={'deck.hex':'c5d443cf226155362ddb5c71faf1a9a590ef8e4ff3f2446bc75ad4acbe0450a4',
    'gelu_groups.hex':'c90dc242db4e559bb159e45ea4c39f273cb52ff9401ad13903e841484804c79e',
    'gelu_shapes.hex':'ae95bcb3e59c2718f22af421c40f529ef506b4992ffac3bc751dd20e4929a4d0'}
DATA='32b3c76db9a4e6a30a51edea36fcd52756061517:experiments/kv260-full-runtime/manifest.json'
DIRECTORIES=['gemma_decoder','gemma_tensor_move','gemma_vector_ops','gemma_q8_exact','gemma_gqa_attention',
    'kv_exp_neg_f32','kv_exp_neg_f32_folded','gemma_fused_ffn','gemma_format_endpoint','gemma_attention_endpoint',
    'gemma_resident_head','kv260_live_prefill']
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
    for name in ('gemma_decoder_kv260','gemma_resident_top','gemma_resident_head','gemma_body_writer',
            'gemma_ffn_pairs','gemma_head_lane','kv_hp_reader','gemma_ffn_fp32_bridge'):
        if name not in modules:raise ValueError('missing module '+name)
    if 'gemma_resident_wrapper' in modules:raise ValueError('the PS wrapper must come from Vivado')
    if 'gemma_exact_ffn' in modules:raise ValueError('the single-port HP2 FFN engine is still packaged')
    return modules
def check_four_ports(out,modules):
    """Head, native projection and native FFN use the same four readers, lanes and one body writer."""
    def text(name):return (out/'rtl'/modules[name]).read_text()
    top=text('gemma_decoder_kv260');head=text('gemma_resident_head');wrapper=text('gemma_resident_top')
    facts={'op14_16_17_on_shared_head':'wire selected_head=cmd_op==14 || cmd_op==16 || cmd_op==17;' in top,
        'hp2_endpoint_is_q40_only':'wire selected_projection=cmd_op==6;' in top and
            '.ENABLE_EXACT_Q8(0),.ENABLE_EXACT_FFN(0)' in top and 'ENABLE_EXACT_FFN(1)' not in top,
        'head_built_with_default_four_body_ports':'gemma_resident_head head(' in top and
            'parameter integer VOCAB_ROWS=262144, BODY_PORTS=4' in head,
        'four_readers_and_lanes':'for(p=0;p<4;p=p+1) begin: port' in head and
            head.count('kv_hp_reader reader(')==1 and head.count('gemma_head_lane lane(')==1,
        'body_writer':head.count('gemma_body_writer #(.PORTS(BODY_PORTS)) dense(')==1,
        'ffn_pairs':head.count('gemma_ffn_pairs pairs(')==1,
        'ps_hp0_to_hp3':all(f'.hp{lane}_araddr(lane_araddr[{lane*32} +: 32])' in wrapper and
            f'.hp{lane}_rdata(lane_rdata[{lane*128} +: 128])' in wrapper for lane in range(4))}
    bad=[n for n,ok in facts.items() if not ok]
    if bad:raise ValueError('four-port structure: '+', '.join(bad))
    return sorted(facts)
def check_deck(deck):
    """Arena seven is one reserved beat and every FFN command reads its matrices where projections hold them."""
    if deck['arena_bytes']!=ARENAS or deck['profile_id']!=0x01080007 or len(deck['ops'])!=546:
        raise ValueError('arena table or profile')
    ffn=[op['words'] for op in deck['ops'] if op['words'][0]==17]
    if len(ffn)!=18 or any(op['words'][0]==13 for op in deck['ops']):raise ValueError('FFN descriptor set')
    if any(word>>28==7 for op in deck['ops'] for word in op['words'][4:8]):raise ValueError('a descriptor addresses region seven')
    for w in ffn:
        gate,down=w[5]&0xfffffff,w[6]&0xfffffff
        if w[2:4]!=[640,640] or w[5]>>28!=1 or w[6]>>28!=1 or w[8:10]!=[688+3*MATRIX,2560] or gate%16 or down%16 or \
            max(gate+2*MATRIX,down+MATRIX)>ARENAS[0] or not (down+MATRIX<=gate or gate+2*MATRIX<=down):
            raise ValueError('FFN descriptor geometry')
    return len(ffn)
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
            ('prepare_system.py','prepare_gqa.py','compile_program.py')]+[GATE]
        # Pin every transitive RTL tree, memory generator, deck compiler and source gate.
        # Includes namespaced HardFloat inputs, pre-generated tables and all four M4 edits.
        pinned_inputs={}
        for path in files:
            object_id=git('rev-parse',f'{READLINE}:{path}').decode().strip()
            if git('rev-parse',f'{checked}:{path}').decode().strip()!=object_id:
                raise ValueError(f'{path} differs from the frozen M4 hardware')
            pinned_inputs[path]=object_id
        # The board adapter, BD, clock/routing gates, ABI and package format stay tied
        # to the reviewed physical implementation. The host collector and freeze may evolve.
        constraints={}
        for name in ('board_ports.py','verify_wrapper.py','ports.tcl','bd.tcl','build.tcl','build.sh','resident.dts','package.sh'):
            path=f'{PACKAGING}/{name}'
            approved=git('show',f'{PHYSICAL_BASE}:{path}')
            if git('show',f'{checked}:{path}')!=approved:
                raise ValueError(f'{path} differs from the approved physical baseline')
            constraints[name]=hashlib.sha256(approved).hexdigest()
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
        native={'native_projection':'shared-head-four-ports','native_ffn':'shared-head-four-ports'}
        if j['routing']!=native or j['ffn_weight_arena']!='projections' or j['duplicated_ffn_arena_bytes']!=0 or \
            j['bitstream_qualified'] is not False:raise ValueError('release receipt is not the native in-place profile')
        # The branch's own integration gate: compile list, dispatch, frozen numeric sources and every FFN descriptor.
        gate=json.loads(subprocess.check_output([sys.executable,str(work/GATE),str(gen),str(m)]))
        deck=json.loads((gen/'deck.json').read_text())
        if deck['rom_sha256']!=sha(gen/'deck.hex') or gate['rom_sha256']!=deck['rom_sha256']:raise ValueError('ROM receipt')
        descriptors=check_deck(deck)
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
            'm4':{'hardware_commit':READLINE,'attention_parent':M4,'read_lines':1,'hardware_input_objects':pinned_inputs,'lanes':4,
                'counter_mem':1,'defines':j['defines']},
            'physical':{'base_commit':PHYSICAL_BASE,'previous_image_commit':PREVIOUS_PHYSICAL,'pinned_files_sha256':constraints,
                'board_top':'gemma_resident_top','decoder_clock_hz':125000000,'pl0_hz':100000000},
            'bitstream_qualified':False,'release_binding':'none; post-route digest binding is a separate owner',
            'native_inputs':{'routing':j['routing'],'ffn_weight_arena':j['ffn_weight_arena'],
                'duplicated_ffn_arena_bytes':0,'ffn_descriptors':descriptors,'matrix_bytes':MATRIX,
                'read_bytes_per_port_per_matrix':SHARD,'read_bytes_per_command':688+3*MATRIX,'source_gate':gate},
            'arena_bytes':deck['arena_bytes'],'reserved_arena7_bytes':deck['arena_bytes'][6],
            'rope':{'fix_commit':ROPE_FIX,'engine':engine,'engine_sha256':sha(work/engine),
                'rounding':'fused x0 product, matching the board A53 library',
                'table':'DDR arena ROPE (base register 0x34), written by the host; no table is built into the PL'},
            'gelu':{'board_table_sha256':BOARD_GELU,'reachable_addresses_equal':reached,
                'compact_rom':['gelu_groups.hex','gelu_shapes.hex']},
            'include_files':{n:includes[n] for n in sorted(includes)},'model_manifest_object':DATA,'model_manifest_sha256':sha(m),
            'top':j['source_top'],'defines':j['defines'],'profile':'0x01080007','op_mask':j['op_mask'],
            'compiled_sources':mapping,'rom_words':546,'rom_files':{p.name:sha(p) for p in (out/'memory').iterdir()}}
        return str(work),receipt
def main():
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path)
    parser.add_argument('--source',default=SOURCE)
    args=parser.parse_args();out=args.directory.resolve();out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists() or out.with_suffix('.tar').exists():raise FileExistsError(out)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage=Path(tmp)/'stage'
        for n in ('rtl','include','memory'):(stage/n).mkdir(parents=True,exist_ok=True)
        scratch,receipt=prepare(stage,args.source)
        generate(stage/'rtl/gemma_resident_top.v')
        modules=check_closure(stage)
        receipt['four_hp_paths']={'ps_ports':[f'S_AXI_HP{lane}_FPD' for lane in range(4)],
            'checked':check_four_ports(stage,modules)}
        # Instance resolution is proved by the Yosys hierarchy check and the Verilator link in smoke.py.
        receipt['definitions']={'modules':len(modules),'duplicate_modules':0,'unresolved_includes':0,
            'unresolved_memory_images':0}
        (stage/'source-manifest.json').write_text(json.dumps(receipt,indent=2)+'\n')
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
