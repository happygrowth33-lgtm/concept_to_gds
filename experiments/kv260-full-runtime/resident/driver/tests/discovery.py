"""Compile both ROM variants from the frozen source, then read real control CSRs."""
from pathlib import Path
import hashlib,json,re,subprocess,sys,tempfile

here=Path(__file__).resolve().parent
source='d2d2de6206ab0c80317859ce0086b3d8084c4f0b'
manifest=Path(sys.argv[1]).resolve()
def git_file(rel):
    return subprocess.check_output(['git','show',source+':designs/gemma_decoder/'+rel],cwd=here)
def digest(data):
    return hashlib.sha256(data).hexdigest()
with tempfile.TemporaryDirectory() as temp:
    tmp=Path(temp)
    compile_script=tmp/'compile_program.py'
    rtl=tmp/'gemma_decoder_control.v'
    top=git_file('rtl/gemma_decoder_kv260.sv')
    compile_script.write_bytes(git_file('compile_program.py'))
    rtl.write_bytes(git_file('rtl/gemma_decoder_control.v'))
    connected=int(re.search(rb"BUILT_OPS\s*=\s*32'h([0-9a-fA-F]+)",top)[1],16)
    assert connected==0x35ffe
    assert b'gemma_decoder_control #(.OP_MASK(BUILT_OPS), .FALLBACK_MASK(0))' in top
    print('source',source,'integrated_top_sha256',digest(top),'controller_sha256',digest(rtl.read_bytes()),flush=True)
    for label,masks,flags,profile,warm,gather in (
        ('native',[connected],['--exact-body','--exact-head','--exact-ffn'],0x01080007,542,545),
        ('offline-q40',[0,0x171e],[],0x01080000,632,636)):
        path=tmp/label
        subprocess.run([sys.executable,compile_script,manifest,path,'--context','2048',*flags],check=True)
        d=json.loads((path/'deck.json').read_bytes())
        assert (d['profile_id'],d['warmup_last_command'],d['last_command'])==(profile,warm,gather)
        assert len(d['ops'])==gather+1 and len((path/'deck.hex').read_text().splitlines())==gather+1
        programmed=0
        for row in d['ops']:
            programmed |= 1<<row['words'][0]
        if flags:
            assert programmed & ~connected == 0
        print(label,'rom_entries',len(d['ops']),'scheduled_mask',hex(programmed),
              'deck_sha256',digest((path/'deck.hex').read_bytes()),flush=True)
        for mask in masks:
            exe=tmp/'discovery'
            params={'MASK':mask,'PROFILE':profile,'WARM':warm,'GATHERED':gather}
            subprocess.run(['iverilog','-g2012','-s','discovery_tb',
                *[f'-Pdiscovery_tb.{k}={v}' for k,v in params.items()],
                '-I',path,'-o',exe,rtl,here/'discovery_tb.v'],check=True)
            subprocess.run(['vvp',exe],check=True)
