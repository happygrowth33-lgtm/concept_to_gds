"""Check an offline board packet against the real decoder and the Linux driver ABI."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from board_ports import bd_expected,expected
from verify_wrapper import verify

def main():
    p=argparse.ArgumentParser();p.add_argument('stage',type=Path);p.add_argument('out',type=Path);arg=p.parse_args()
    if not __debug__:
        raise RuntimeError('smoke requires Python assertions enabled')
    stage=arg.stage.resolve();out=arg.out.resolve();out.mkdir(parents=True,exist_ok=False)
    def run(argv,**kwargs):return subprocess.run(argv,check=True,text=True,**kwargs)
    for row in (stage/'SHA256SUMS').read_text().splitlines():
        h,n=row.split('  ',1)
        if hashlib.sha256((stage/n).read_bytes()).hexdigest()!=h:raise ValueError(n)
    source=next((stage/'rtl').glob('*_gemma_decoder_kv260.sv'))
    run(['yosys','-Q','-p',f'read_verilog -sv -lib "{source}"; write_json "{out}/pins.json"'],stdout=subprocess.DEVNULL)
    ports=json.loads((out/'pins.json').read_text())['modules']['gemma_decoder_kv260']['ports']
    actual={n:(v['direction'],len(v['bits'])) for n,v in ports.items()}
    required={n:(io+'put',w) for n,(io,w) in expected().items()}
    if actual!=required:raise ValueError('real packed top ports differ: '+str(set(actual.items())^set(required.items())))
    # This model represents only the future PS/SmartConnect macro. It is generated
    # exclusively in smoke output; no DUT stub is compiled or included in the archive.
    stub=out/'gemma_resident_wrapper.v'
    ps=bd_expected();lines=[f'{io} wire [{width-1}:0] {n}' for n,(io,width) in ps.items()]
    stub.write_text('module gemma_resident_wrapper(\n'+',\n'.join(lines)+'\n); endmodule\n')
    verify(stub,ps)
    # The container that runs Vivado has no Python, so the build uses the Tcl form of the same check.
    run(['tclsh',stage/'ports.tcl',stub,stage/'board-ports.txt'],stdout=subprocess.DEVNULL)
    for n,(old,new) in {'width':('[127:0] hp2_rdata','[126:0] hp2_rdata'),'direction':('output wire [0:0] decoder_resetn',
            'input wire [0:0] decoder_resetn'),'missing':('input wire [0:0] hp3_wlast,\n','')}.items():
        broken=out/f'mutant-{n}.v';text=stub.read_text();assert text.count(old)==1,old
        broken.write_text(text.replace(old,new))
        if subprocess.run(['tclsh',stage/'ports.tcl',broken,stage/'board-ports.txt'],capture_output=True).returncode==0:
            raise ValueError('Tcl port check accepted a wrong wrapper: '+n)
    # Vivado selects the language from the suffix: every .v file must parse as plain Verilog.
    for source_file in sorted((stage/'rtl').glob('*.v')):
        run(['yosys','-Q','-q','-p',f'read_verilog -defer -DGQA_FOLDED_EXP -DGQA_OUTPUT_LOOKAHEAD -I../include "{source_file}"'],
            cwd=stage/'memory',stdout=subprocess.DEVNULL)
    # Elaborate the real top from the staged files only, resolving parameters and every selected ROM image.
    files=' '.join(f'"{p}"' for p in sorted((stage/'rtl').iterdir()) if p.name!='gemma_resident_top.v')
    with (out/'elaborate.log').open('w') as f:
        run(['yosys','-Q','-p','read_verilog -defer -sv -DGQA_FOLDED_EXP -DGQA_OUTPUT_LOOKAHEAD -I../include '+files+
            '; hierarchy -check -top gemma_decoder_kv260; select -assert-count 4 gemma_gqa_attention/c:lanes*.lane'+
            '; select gemma_gqa_attention; write_rtlil -selected "'+str(out/'attention.il')+'"; select -clear; tee -o "'+str(out/'modules.txt')+'" ls'],
            cwd=stage/'memory',stdout=f,stderr=subprocess.STDOUT)
    attention=(out/'attention.il').read_text()
    for name,value in (('LANES',4),('COUNTER_MEM',1)):
        if not re.search(r'^  parameter \\'+name+r' '+str(value)+r'$',attention,re.M):
            raise ValueError('elaborated M4 parameter '+name)
    # Elaborate through the actual firmware wrapper. Only the PS/SmartConnect macro is modeled.
    # A read-line disable at this exact instantiation must remove the 32 by 128-bit line memory.
    board_top=stage/'rtl/gemma_resident_top.v'
    disabled=out/'disabled-board-top.v'
    marker='gemma_decoder_kv260 decoder('
    assert board_top.read_text().count(marker)==1
    disabled.write_text(board_top.read_text().replace(marker,'gemma_decoder_kv260 #(.READ_LINES(0)) decoder('))
    for board,enabled in ((board_top,True),(disabled,False)):
        log=out/('readline-elaboration.log' if enabled else 'disabled-elaboration.log')
        command=('read_verilog -defer -sv -DGQA_FOLDED_EXP -DGQA_OUTPUT_LOOKAHEAD -I../include '+files+
            f' "{board}" "{stub}"; hierarchy -check -top gemma_resident_top'+
            '; select -assert-count 1 gemma_resident_top/c:decoder'+
            '; select -assert-count 1 *gemma_decoder_kv260*/c:system'+
            '; select -assert-count 1 *gemma_decoder_system*/c:scheduler'+
            '; select -assert-count 1 *gemma_decoder_system*/c:transport'+
            '; select -assert-count 1 *gemma_tensor_axi*/m:lines.data')
        if enabled:
            command+=('; select *gemma_tensor_axi* *gemma_decoder_system* gemma_decoder_kv260'+
                '; write_rtlil -selected "'+str(out/'readline.il')+'"')
        with log.open('w') as f:
            result=subprocess.run(['yosys','-Q','-p',command],cwd=stage/'memory',stdout=f,stderr=subprocess.STDOUT)
        if enabled and result.returncode:
            raise ValueError('physical wrapper failed HP0 read-line hierarchy check: '+str(log))
        if not enabled and (result.returncode==0 or 'selection contains 0 elements' not in log.read_text() or
                '*gemma_tensor_axi*/m:lines.data' not in log.read_text().split('ERROR:')[-1]):
            raise ValueError('disabled controller did not fail the HP0 line memory check: '+str(log))
    il=(out/'readline.il').read_text()
    mod={}
    for name,body in re.findall(r'^module (.+?)\n(.*?)^end$',il,re.M|re.S):
        mod[name]=body
    def child(module,instance):
        match=re.search(r'^  cell (\S+) '+re.escape(chr(92)+instance)+r'$',mod[module],re.M)
        if not match:raise ValueError(f'missing child {module}.{instance}')
        return match[1]
    decoder=chr(92)+'gemma_decoder_kv260'
    system=child(decoder,'system')
    transport=child(system,'transport')
    for module in (decoder,system,transport):
        if not re.search(r'^  parameter '+re.escape(chr(92)+'READ_LINES')+r' 1$',mod[module],re.M):
            raise ValueError('READ_LINES disabled in '+module)
    if 'memory width 128 size 32 '+chr(92)+'lines.data' not in mod[transport]:
        raise ValueError('missing elaborated HP0 line storage')
    elaborated=(out/'elaborate.log').read_text()
    for name in ('deck.hex','gelu_groups.hex','gelu_shapes.hex'):
        assert (stage/'memory'/name).is_file()
    assert 'gelu.hex' not in elaborated and 'mulAddRecFN' in elaborated
    # Yosys stops on an unknown or doubly defined module, so reaching here means none exist.
    linked=(out/'modules.txt').read_text()
    for name in ('gemma_resident_head','gemma_body_writer','gemma_ffn_pairs','gemma_head_lane','kv_hp_reader'):
        assert name in linked,name
    assert 'gemma_exact_ffn' not in linked
    bd=(stage/'bd.tcl').read_text();top=(stage/'rtl/gemma_resident_top.v').read_text()
    assert 'connect_bd_net [get_bd_pins rst/peripheral_aresetn] $fabric_rst_port' in bd
    assert 'connect_bd_net [get_bd_pins fabric_clock/locked] [get_bd_pins rst/dcm_locked]' in bd
    assert 'set_property CONFIG.POLARITY ACTIVE_LOW $fabric_rst_port' in bd
    assert '.decoder_resetn(resetn)' in top and '.resetn(resetn)' in top and '.clk(clk)' in top
    assert not re.search(r'create_bd_cell[^\n]*-type\s+module|module_ref',bd)
    manifest=json.loads((stage/'source-manifest.json').read_text())
    assert manifest['reserved_arena7_bytes']==16 and manifest['arena_bytes'][6]==16
    assert manifest['native_inputs']['routing']=={'native_projection':'shared-head-four-ports','native_ffn':'shared-head-four-ports'}
    assert manifest['native_inputs']['read_bytes_per_port_per_matrix']==348160
    assert manifest['four_hp_paths']['ps_ports']==[f'S_AXI_HP{lane}_FPD' for lane in range(4)]
    assert manifest['definitions']['duplicate_modules']==0 and manifest['bitstream_qualified'] is False
    assert 'board A53' in manifest['rope']['rounding']
    deck=json.loads((stage/'deck.json').read_text())
    assert deck['arena_bytes']==manifest['arena_bytes'] and deck['rom_sha256']==manifest['rom_files']['deck.hex']
    for name,digest in manifest['rom_files'].items():
        assert hashlib.sha256((stage/'memory'/name).read_bytes()).hexdigest()==digest
    with (out/'real-rtl-lint.log').open('w') as f:
        run(['verilator','--lint-only','-Wno-fatal','--top-module','gemma_resident_top',
            '--Mdir',str(out/'obj'),'-DGQA_FOLDED_EXP','-DGQA_OUTPUT_LOOKAHEAD','-I'+str(stage/'include'),
            *sorted((stage/'rtl').iterdir()),stub],cwd=stage/'memory',stdout=f,stderr=subprocess.STDOUT)
    lint=(out/'real-rtl-lint.log').read_text()
    for line in lint.splitlines():
        if line.startswith(('%Warning-PIN','%Warning-WIDTH')) and 'gemma_resident_top.v:' in line:
            raise ValueError(line)
    dtb=out/'resident.dtbo'
    run(['dtc','-@','-I','dts','-O','dtb','-o',dtb,stage/'resident.dts'])
    def dt(path,prop,typ):
        return subprocess.check_output(['fdtget','-t',typ,dtb,path,prop],text=True).strip()
    root='/fragment@1/__overlay__';dec=root+'/gemma-decoder@a0800000'
    assert dt(dec,'reg','x')=='0 a0800000 0 10000'
    assert dt(dec,'compatible','s')=='nexus,kv260-gemma-decoder-1.0'
    assert dt(dec,'clock-names','s')=='pl0_ref' and dt(dec,'clocks','x').split()[-1]=='47'
    assert dt(root+'/afi-gemma-resident','config-afi','x')=='4 0 5 0 6 0 7 0 8 0 9 0 a 0 b 0'
    assert dt('/fragment@0/__overlay__','firmware-name','s')=='kv260-gemma-resident.bit.bin'
    run(['bash','-n',stage/'build.sh'])
    tcl='foreach name {bd.tcl build.tcl} { set f [open $name];set code [read $f];close $f;if {![info complete $code]} {error $name} }'
    run(['tclsh'],cwd=stage,input=tcl+'\n')
    v=(stage/'rtl/gemma_resident_top.v').read_text()
    for n,(_,width) in expected().items():
        if n.startswith('m_axi_'):
            sig=n[6:];w=width//4
            assert f'.{n}(lane_{sig})' in v
            for lane in range(4):assert f'.hp{lane}_{sig}(lane_{sig}[{lane*w} +: {w}])' in v
    info={'decoder_commit':manifest['source_commit'],'m4_hardware_commit':manifest['m4']['hardware_commit'],
        'hp0_readline':{'physical_top':'gemma_resident_top','decoder_system_transport_READ_LINES':[1,1,1],
            'storage_words':32,'word_bits':128,'disabled_controller_rejected':True},
        'elaborated_attention':{'LANES':4,'COUNTER_MEM':1,'lane_cells':4},'tcl_port_check_and_3_mutants':'pass',
        'verilog_suffix_files_parse_as_verilog':len(list((stage/'rtl').glob('*.v'))),
        'yosys_elaboration_of_real_top':'pass','unresolved_or_duplicate_modules':0,
        'linked_shared_engine':'head, body writer, FFN pairs, four lanes and readers; no HP2 FFN engine',
        'reserved_arena7_bytes':16,'rom_sha256':manifest['rom_files'],
        'reset':'active-low proc_sys_reset peripheral reset after MMCM lock',
        'processor_ports':len(actual),'expected_ps_bd_ports':len(ps),'real_processor_hierarchy_verilator':'pass',
        'all_4_hp_lane_bit_slices':'pass','dtb_driver_abi_and_afi':'pass','board_edge_model':'simulation only',
        'vivado_execution':'physical-owner evidence is separate'}
    (out/'smoke.json').write_text(json.dumps(info,indent=2)+'\n');print(json.dumps(info))
if __name__=='__main__':main()
