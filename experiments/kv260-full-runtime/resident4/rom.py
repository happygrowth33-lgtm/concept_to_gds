"""Pinned command ROM of the four-port package: emit, audit and trace to hardware source.

emit    writes deck.json/deck.hex/deck.vh from the committed ROM words alone.
audit   re-derives, from the tensor directory, what every weight descriptor may
        address. It shares no code with the hardware compiler.
source  recompiles the ROM with the hardware owner's compiler at the pinned
        commit and requires identical bytes.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROFILE = json.loads((HERE/'profile.json').read_text())
HW, ROM = PROFILE['hardware'], PROFILE['rom']
SIZE = [a['bytes'] for a in PROFILE['arenas']]
PROJ, COEF, HEAD, SCRATCH, CACHE, ROPE, RESERVED = range(1, 8)
MATRIX, PORTS = HW['ffn']['matrix_bytes'], HW['ffn']['ports']


def need(ok, message):
    if not ok:
        raise ValueError('ROM audit: '+message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_hex(path=HERE/'rom/deck.hex'):
    raw = path.read_bytes()
    need(sha(raw) == ROM['sha256'], 'committed ROM bytes differ from the pinned digest')
    rows = []
    for line in raw.decode().splitlines():
        need(len(line) == 80, 'ROM row is not ten 32-bit words')
        rows.append([int(line[72-8*k:80-8*k], 16) for k in range(10)])
    return rows


def header():
    """deck.vh as the hardware compiler writes it; from_source() requires identical bytes."""
    return (f"    localparam [9:0] LAST_COMMAND = 10'd{HW['gather_retire']};\n"
            f"    localparam [9:0] WARMUP_LAST = 10'd{HW['warmup_retire']};\n"
            f"    localparam [15:0] MAX_POSITION = 16'd{HW['context']};\n"
            f"    localparam [31:0] PROFILE_ID = 32'h{HW['profile_id']:08x};\n" +
            "\n".join(f"    localparam [31:0] ARENA_{i}_BYTES = 32'd{size};" for i, size in enumerate(SIZE, 1))+"\n")


def emit(out):
    rows = load_hex()
    out.mkdir(parents=True, exist_ok=True)
    ops = []
    for pc, words in enumerate(rows):
        layer = words[1] & 0xff
        ops.append({'id': pc, 'name': f'pc{pc}', 'layer': layer-256 if layer > 127 else layer,
                    'head': (words[1] >> 8) & 0xff, 'words': words})
    deck = {'model_sha256': PROFILE['model_sha256'], 'arena_bytes': SIZE, 'rope_positions': HW['context'],
            'profile_id': HW['profile_id'], 'warmup_last_command': HW['warmup_retire'],
            'last_command': HW['gather_retire'], 'ops': ops,
            'tensor_directory_sha256': ROM['tensor_directory_sha256'], 'rom_sha256': ROM['sha256'],
            'package': PROFILE['package']}
    (out/'deck.hex').write_bytes((HERE/'rom/deck.hex').read_bytes())
    (out/'deck.vh').write_text(header())
    (out/'deck.json').write_text(json.dumps(deck, indent=2)+'\n')
    return deck


def shards(base):
    """Byte span each HP port reads for one matrix: four equal consecutive row shards."""
    step = MATRIX // PORTS
    return [(base+port*step, step) for port in range(PORTS)]


def audit(tensor_directory):
    raw = tensor_directory.read_bytes()
    need(sha(raw) == ROM['tensor_directory_sha256'], 'tensor directory differs from the one the ROM was compiled for')
    index = json.loads(raw)
    need(index['model_sha256'] == PROFILE['model_sha256'], 'tensor directory is for another checkpoint')
    need({s['name']: s['length'] for s in index['segments']} ==
         {'projections': SIZE[0], 'vectors': SIZE[1], 'head': SIZE[2]} and
         all(s['sha256'] == a['sha256'] for s in index['segments'] for a in PROFILE['arenas'] if a['name'] == s['name']),
         'packed segments differ from the arena table')
    at = {(t['segment'], t['offset']): t for t in index['tensors']}
    by_name = {t['name']: t for t in index['tensors']}
    rows = load_hex()
    need(len(rows) == ROM['entries'] == HW['gather_retire']+1, 'ROM length')
    scheduled, spans, ffn, linear, coefficient_reads = 0, [], {}, {}, 0
    for pc, (op, labels, width, count, src0, src1, src2, dst, rd, wr) in enumerate(rows):
        scheduled |= 1 << op
        layer = labels & 0xff
        need(op != 13 and op != 6 and op != 7 and op != 15, f'pc {pc} uses an operation outside the native profile')
        for word in (src0, src1, src2, dst):
            region, offset = word >> 28, word & 0x0fffffff
            need(word == 0 or 1 <= region <= 6, f'pc {pc} addresses region {region}')
            need(word == 0 or offset < SIZE[region-1], f'pc {pc} starts outside region {region}')
            need(offset % 16 == 0, f'pc {pc} address is not 16-byte aligned')
            if region in (HEAD, CACHE, ROPE):
                need(offset == 0, f'pc {pc} offsets a device-indexed region')
        need(dst == 0 or (dst >> 28 == SCRATCH and (dst & 0x0fffffff)+wr <= SIZE[SCRATCH-1]) or
             (op == 10 and dst == 0), f'pc {pc} writes outside scratch')
        need(src0 == 0 or src0 >> 28 in ((CACHE,) if op == 1 else (HEAD,) if op == 2 else (SCRATCH,)),
             f'pc {pc} activation source')
        if op == 16:
            tensor = at.get(('projections', src1 & 0x0fffffff))
            need(src1 >> 28 == PROJ and tensor and tensor['type'] == 'Q8_0' and tensor['shape'] == [width, count] and
                 tensor['length'] == width//32*34*count and tensor['name'].startswith(f'blk.{layer}.attn_') and
                 rd == ((width//32*34+15) & ~15)+tensor['length'] and wr == count*4, f'pc {pc} projection descriptor')
            spans.append((tensor['offset'], tensor['length'], tensor['name']))
            linear[tensor['name']] = src1 & 0x0fffffff
        elif op == 17:
            gate, up, down = (by_name[f'blk.{layer}.ffn_{role}.weight'] for role in ('gate', 'up', 'down'))
            need(all(t['segment'] == 'projections' and t['type'] == 'Q8_0' and t['length'] == MATRIX
                     for t in (gate, up, down)) and gate['shape'] == up['shape'] == [640, 2048] and
                 down['shape'] == [2048, 640], f'layer {layer} FFN tensors')
            need(src1 == (PROJ << 28) | gate['offset'] and up['offset'] == gate['offset']+MATRIX and
                 src2 == (PROJ << 28) | down['offset'] and (width, count) == (640, 640) and
                 rd == HW['ffn']['read_bytes_per_command'] == 688+3*MATRIX and wr == 2560 and layer not in ffn,
                 f'pc {pc} in-place FFN descriptor')
            # Each port's shard is whole rows of whole 16-byte beats.
            need(MATRIX % PORTS == 0 and all(length == HW['ffn']['shard_bytes'] and start % 16 == 0 and
                 length % 680 == 0 and length % 2176 == 0 for t in (gate, up, down) for start, length in shards(t['offset'])),
                 'shard geometry')
            ffn[layer] = {'pc': pc, 'gate': gate['offset'], 'up': up['offset'], 'down': down['offset']}
            spans += [(t['offset'], MATRIX, t['name']) for t in (gate, up, down)]
        elif op == 4:
            tensor = at.get(('vectors', src1 & 0x0fffffff))
            need(src1 >> 28 == COEF and tensor and tensor['type'] == 'F32' and tensor['length'] == width*4 and
                 (tensor['name'].startswith(f'blk.{layer}.') if layer != 0xff else tensor['name'] == 'output_norm.weight'),
                 f'pc {pc} coefficient descriptor')
            coefficient_reads += 1
        elif op in (2, 14):
            need((src0 if op == 2 else src1) == HEAD << 28 and (width, count) == (640, HW['vocab']), f'pc {pc} head')
        elif op == 8:
            need(src1 == ROPE << 28 and 2*HW['context']*1024 == SIZE[ROPE-1], f'pc {pc} RoPE table')
        else:
            need(src1 >> 28 in (0, SCRATCH, CACHE) and src2 >> 28 in (0, CACHE), f'pc {pc} unexpected weight source')
    need(scheduled == ROM['scheduled_mask'] and scheduled & ~HW['op_mask'] == 0, 'scheduled operations')
    need(sorted(ffn) == list(range(18)), 'FFN descriptors')
    spans.sort()
    need(spans[0][0] == 0 and all(a[0]+a[1] == b[0] for a, b in zip(spans, spans[1:])) and
         spans[-1][0]+spans[-1][1] == SIZE[PROJ-1], 'projection arena is not read exactly once in place')
    need([r[0] for r in rows[HW['warmup_retire']:]] == [12, 4, 5, 14] and rows[0][0] == 1, 'tail layout')
    return {'rom_sha256': ROM['sha256'], 'entries': len(rows), 'scheduled_mask': hex(scheduled),
            'region_seven_references': 0, 'projection_tensors_read_in_place': len(spans),
            'projection_bytes_covered_once': sum(s[1] for s in spans), 'coefficient_descriptors': coefficient_reads,
            'ffn_descriptors': len(ffn), 'ffn_shards_per_matrix': PORTS, 'ffn_shard_bytes': HW['ffn']['shard_bytes'],
            'ffn': {str(k): v for k, v in sorted(ffn.items())}, 'linear': linear}


def from_source(tensor_directory, repository=HERE):
    """Recompile with the hardware owner's compiler at the pinned commit; bytes must match."""
    relative = 'designs/gemma_decoder/compile_program.py'
    script = subprocess.check_output(['git', 'show', f"{HW['source_commit']}:{relative}"], cwd=repository)
    need(sha(script) == HW['source_sha256'][relative], 'hardware compiler differs from the pinned source')
    for name, want in HW['source_sha256'].items():
        need(sha(subprocess.check_output(['git', 'show', f"{HW['source_commit']}:{name}"], cwd=repository)) == want,
             'pinned hardware source changed: '+name)
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        (tmp/'compile_program.py').write_bytes(script)
        subprocess.run([sys.executable, tmp/'compile_program.py', tensor_directory.resolve(), tmp/'out',
                        *ROM['compile_flags']], check=True, stdout=subprocess.DEVNULL)
        need((tmp/'out/deck.hex').read_bytes() == (HERE/'rom/deck.hex').read_bytes(), 'recompiled ROM differs')
        deck = json.loads((tmp/'out/deck.json').read_text())
        need(deck['arena_bytes'] == SIZE and deck['profile_id'] == HW['profile_id'], 'recompiled geometry differs')
        need((tmp/'out/deck.vh').read_text() == header(), 'hardware header (arena sizes, counts, profile) differs')
    return {'source_commit': HW['source_commit'], 'rom_sha256': ROM['sha256'], 'identical_bytes': True,
            'pinned_sources': HW['source_sha256']}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('emit').add_argument('out', type=Path)
    for name in ('audit', 'source'):
        sub.add_parser(name).add_argument('tensor_directory', type=Path, nargs='?', default=HERE.parent/'manifest.json')
    a = p.parse_args()
    if a.command == 'emit':
        deck = emit(a.out)
        print(json.dumps({k: v for k, v in deck.items() if k != 'ops'}, indent=2))
    else:
        print(json.dumps((audit if a.command == 'audit' else from_source)(a.tensor_directory), indent=2))
