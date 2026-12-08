"""Bound the private wrapper's overhead separately from a preserved full-function head macro."""
from pathlib import Path
import hashlib,json,re,subprocess,sys,tempfile
ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
def check(c,why):
    if not c:raise ValueError(why)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def run(old,out):
    old=old.resolve();out=out.resolve();out.mkdir()
    manifest={}
    globs=['designs/gemma_q8_exact/rtl/hardfloat/*','designs/gemma_q8_exact/rtl/gemma_q8_exact.sv',
           'designs/gemma_fused_ffn/rtl/pfl_fused_input.v','designs/kv260_live_prefill/rtl/kv_hp_reader.v',
           'designs/gemma_fused_ffn/rtl/ffn_div.sv','designs/gemma_fused_ffn/rtl/ffn_gelu_compact.sv',
           'designs/gemma_fused_ffn/rtl/gemma_ffn_bridge.sv','designs/gemma_fused_ffn/rtl/ffn_numeric.svh',
           'designs/gemma_resident_head/rtl/*.sv']
    for pattern in globs:
        for path in (old/'src').glob(pattern):
            if path.suffix not in {'.v','.sv','.svh','.vi','.vh'}:continue
            n=path.relative_to(old/'src')
            check(sha(path)==sha(ROOT/n),'source mismatch: '+str(n))
            manifest[str(n)]=sha(path)
    for n in ['gelu_groups.hex','gelu_shapes.hex']:
        check(sha(old/n)==sha(ROOT/'designs/gemma_fused_ffn/rtl'/n),n)
        manifest[n]=sha(old/n)
    check(len(manifest)>25,'incomplete mapped source binding')
    report=json.loads((old/'candidate.json').read_bytes())
    prior_log=(old/'candidate.log').read_text()
    check('synth_xilinx -family xcup' in prior_log and 'gemma_resident_head' in report['modules'].keys().__str__(),'wrong head map')
    fields=['LUT1','LUT2','LUT3','LUT4','LUT5','LUT6','FDRE','FDSE','DSP48E2','RAMB18E2','RAMB36E2']
    core=report['design']['num_cells_by_type']
    def summarize(c):
        return {'raw_lut1_6':sum(c.get(n,0) for n in fields[:6]),'ff':sum(v for k,v in c.items() if k.startswith('FD')),
                'dsp48e2':c.get('DSP48E2',0),'ramb18e2':c.get('RAMB18E2',0),'ramb36e2':c.get('RAMB36E2',0),
                'uram':sum(v for k,v in c.items() if k.startswith('URAM'))}
    wrapper=(HERE/'op16_pair.sv').read_text()
    area={}
    for mode in (0,1):
        # Give Yosys a constant batch mode and elaborate only one head for the control.
        # The command HDL/behavior of the retained head is byte-identical.
        text=wrapper.replace('cmd_valid,pair_mode,input','cmd_valid,input').replace('wire [1:0] busy_ready',f"wire pair_mode=1'b{mode};\n    wire [1:0] busy_ready")
        if mode==0:text=text.replace('h<2;h=h+1','h<1;h=h+1')
        src=out/f'wrapper{mode}.sv';src.write_text(text)
        info=out/f'glue{mode}.json'
        command=(f'read_verilog -sv -lib "{ROOT}/designs/gemma_resident_head/rtl/gemma_resident_head.sv"; '
                 f'read_verilog -sv "{src}"; synth_xilinx -family xcup -noiopad -noclkbuf -flatten -top op16_pair; '
                 f'tee -o "{info}" stat -json')
        with (out/f'glue{mode}.log').open('w') as log:subprocess.run(['nice','-n','15','yosys','-Q','-p',command],stdout=log,stderr=subprocess.STDOUT,check=True)
        cells=json.loads(info.read_bytes())['modules']['\\op16_pair']['num_cells_by_type']
        check(cells['gemma_resident_head']==mode+1,'wrong head macro count')
        glue=summarize(cells);macro=summarize(core)
        area[str(mode)]={'macro_instances':mode+1,'mapped_glue':glue,'preserved_macro_estimate':
                         {k:glue[k]+(mode+1)*v for k,v in macro.items()}}
    result={'method':'real wrapper mapped with full-function pre-mapped head macros preserved; flat specialization and cross-instance merging unmeasured',
            'macro_source_file_count':len(manifest),'macro_matching_files_sha256':manifest,
            'macro_report_sha256':sha(old/'candidate.json'),'macro_map_command':prior_log.splitlines()[1].split('; ')[-3:],
            'yosys':report['creator'],'single_full_function_macro':summarize(core),'points':area}
    (out/'area.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(area))
if __name__=='__main__':run(*(Path(a) for a in sys.argv[1:]))
