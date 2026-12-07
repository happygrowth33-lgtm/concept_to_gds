"""Recompile the four-port ROM at the pinned hardware commit and read the real control CSRs.

usage: python3 tests/discovery.py ../../manifest.json
The control RTL is byte-identical to the HP2 package's, and the CSRs it reports
(ID, profile, mask, counts, arenas 4 to 6) are the same values. This test records that
fact: nothing readable over AXI-Lite separates the two images.
"""
from pathlib import Path
import hashlib, json, re, subprocess, sys, tempfile

here = Path(__file__).resolve().parent
profile = json.loads((here.parent.parent/'profile.json').read_text())
hw, source = profile['hardware'], profile['hardware']['source_commit']
manifest = Path(sys.argv[1]).resolve()
bench = here.parent.parent.parent/'resident/driver/tests/discovery_tb.v'


def git_file(rel):
    data = subprocess.check_output(['git', 'show', f'{source}:designs/gemma_decoder/{rel}'], cwd=here)
    assert hashlib.sha256(data).hexdigest() == hw['source_sha256']['designs/gemma_decoder/'+rel], rel
    return data


with tempfile.TemporaryDirectory() as temp:
    tmp = Path(temp)
    (tmp/'compile_program.py').write_bytes(git_file('compile_program.py'))
    (tmp/'gemma_decoder_control.v').write_bytes(git_file('rtl/gemma_decoder_control.v'))
    top = git_file('rtl/gemma_decoder_kv260.sv')
    connected = int(re.search(rb"BUILT_OPS\s*=\s*32'h([0-9a-fA-F]+)", top)[1], 16)
    assert connected == hw['op_mask']
    assert b'gemma_decoder_control #(.OP_MASK(BUILT_OPS), .FALLBACK_MASK(0))' in top
    assert b'wire selected_head=cmd_op==14 || cmd_op==16 || cmd_op==17;' in top and b'ENABLE_EXACT_FFN(1)' not in top
    subprocess.run([sys.executable, tmp/'compile_program.py', manifest, tmp/'native', *profile['rom']['compile_flags']],
                   check=True)
    deck = json.loads((tmp/'native/deck.json').read_bytes())
    rom = (tmp/'native/deck.hex').read_bytes()
    assert hashlib.sha256(rom).hexdigest() == profile['rom']['sha256'] == deck['rom_sha256']
    assert rom == (here.parent.parent/'rom/deck.hex').read_bytes()
    assert deck['arena_bytes'] == [a['bytes'] for a in profile['arenas']]
    scheduled = 0
    for row in deck['ops']:
        scheduled |= 1 << row['words'][0]
    assert scheduled == profile['rom']['scheduled_mask'] and scheduled & ~connected == 0
    print('source', source, 'integrated_top_sha256', hashlib.sha256(top).hexdigest(), 'controller_sha256',
          hw['source_sha256']['designs/gemma_decoder/rtl/gemma_decoder_control.v'], flush=True)
    print('four-port rom_entries', len(deck['ops']), 'scheduled_mask', hex(scheduled), 'deck_sha256',
          profile['rom']['sha256'], 'arena7_bytes', deck['arena_bytes'][6], flush=True)
    params = {'MASK': connected, 'PROFILE': hw['profile_id'], 'WARM': hw['warmup_retire'], 'GATHERED': hw['gather_retire']}
    subprocess.run(['iverilog', '-g2012', '-s', 'discovery_tb', *[f'-Pdiscovery_tb.{k}={v}' for k, v in params.items()],
                    '-I', tmp/'native', '-o', tmp/'discovery', tmp/'gemma_decoder_control.v', bench], check=True)
    out = subprocess.check_output(['vvp', tmp/'discovery'], text=True)
    print(next(line for line in out.splitlines() if line.startswith('PASS')), flush=True)
    print('NOTE these CSR values equal the HP2 fused-FFN image; identity rests on the released bitstream digest and overlay.')
