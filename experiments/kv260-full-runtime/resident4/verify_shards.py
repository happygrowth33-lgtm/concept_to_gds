"""Check the packed arena and the per-port FFN shards against the native Cortex-A53 capture.

For every FFN descriptor of the pinned ROM, each of gate, up and down is cut into
the four consecutive row shards the HP ports read in place. Each shard is read from
the packed projection arena at the address the ROM gives, compared with the
checkpoint bytes, and scored by shard_oracle.c against scores captured on the board
CPU. Mutations and wrong addressings must each be detected.
"""
import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
import rom
from runtime import GEOMETRY, PROFILE, digest, require

HERE = Path(__file__).resolve().parent
# Native Cortex-A53 capture of one six-token prefill and one decode step (254 projection jobs).
ORACLE = {'index': 'db18abc5b35430e7fa8eaa7bfc738dd688c10bc97e185fee459a11179ad8b350',
          'capture': '395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2'}
MATRIX, PORTS = rom.MATRIX, rom.PORTS
ROLES = (('gate', 640, 2048), ('up', 640, 2048), ('down', 2048, 640))


def plan(audit, tensors, jobs, variant='rom'):
    lines = []
    for layer in range(18):
        where = audit['ffn'][str(layer)]
        for role, width, rows in ROLES:
            tensor = tensors[f'blk.{layer}.ffn_{role}.weight']
            base = where[role]
            if variant == 'swap-gate-up' and role != 'down':
                base = where['up' if role == 'gate' else 'gate']
            if variant == 'legacy-fused-offsets':
                # What the HP2 ROM would address if its region-seven offsets were applied to this arena.
                base = layer*3*MATRIX+ROLES.index((role, width, rows))*MATRIX
            for port, (start, length) in enumerate(rom.shards(base)):
                per = rows//PORTS
                if variant == 'rotate-ports':
                    start = base+((port+1) % PORTS)*length
                for phase in ('prefill', 'decode'):
                    job = jobs[phase, tensor['name']]
                    require((job['K'], job['rows'], job['weight_offset'], job['weight_bytes']) ==
                            (width, rows, tensor['offset'], MATRIX), 'capture job shape')
                    lines.append(f"L{layer:02d}-{role}-p{port}-{phase} {start} {length} {width} {rows} {port*per} {per} "
                                 f"{job['batch']} {job['input_offset']} {job['native_f32_offset']} "
                                 f"{tensor['source_offset']+port*length}\n")
    return lines


def whole(audit, tensors, jobs):
    """The 72 attention projections, each scored whole at its ROM address."""
    lines = []
    for name, base in sorted(audit['linear'].items()):
        tensor = tensors[name]
        for phase in ('prefill', 'decode'):
            job = jobs[phase, name]
            require((job['weight_offset'], job['weight_bytes']) == (tensor['offset'], tensor['length']), 'capture job')
            lines.append(f"{name}-{phase} {base} {tensor['length']} {job['K']} {job['rows']} 0 {job['rows']} "
                         f"{job['batch']} {job['input_offset']} {job['native_f32_offset']} {tensor['source_offset']}\n")
    return lines


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('arenas', 'model', 'index', 'capture', 'receipt'):
        p.add_argument('--'+name, type=Path, required=True)
    p.add_argument('--legacy-fused', type=Path, help='HP2 package fused.bin, to show the same bytes are now read in place')
    p.add_argument('--cc', default='cc')
    a = p.parse_args()
    private = json.loads(a.arenas.read_text())
    require(private['package'] == PROFILE['package'] and private['geometry_sha256'] == GEOMETRY, 'arena manifest')
    arena = Path(private['arenas'][0]['source'])
    require(digest(arena) == PROFILE['arenas'][0]['sha256'] and digest(a.model) == PROFILE['model_sha256'] and
            digest(a.index) == ORACLE['index'] and digest(a.capture) == ORACLE['capture'], 'pinned input digest')
    audit = rom.audit(HERE.parent/'manifest.json')
    tensors = {t['name']: t for t in json.loads((HERE.parent/'manifest.json').read_text())['tensors']}
    jobs = {(j['phase'], j['tensor']): j for j in json.loads(a.index.read_text())['jobs']}
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        exe = tmp/'shard_oracle'
        subprocess.run([a.cc, '-std=gnu11', '-O2', '-ffp-contract=off', '-Wall', '-Wextra', '-Werror',
                        HERE/'shard_oracle.c', '-o', exe], check=True)

        def run(lines, flip=None, source=True):
            (tmp/'plan').write_text(''.join(lines))
            r = subprocess.run([exe, arena, a.capture, tmp/'plan', a.model if source else '-',
                                *([str(flip)] if flip is not None else [])], capture_output=True, text=True)
            require(r.returncode in (0, 1), r.stderr)
            return r.returncode, json.loads(r.stdout)

        good = plan(audit, tensors, jobs)
        code, result = run(good)
        # The last block's prefill job is gathered to one position upstream, so the capture has 17*7+2 FFN positions.
        positions = sum(jobs[phase, f'blk.{layer}.ffn_gate.weight']['batch'] for layer in range(18)
                        for phase in ('prefill', 'decode'))
        require(code == 0 and result['score_mismatches'] == 0 and result['plan_rows'] == len(good) == 18*3*PORTS*2 and
                result['shards_equal_to_checkpoint'] == len(good) and
                positions == 121 and
                result['scores_compared'] == positions*(2048+2048+640), 'shard scores differ from the native capture')
        per_port = [sum(int(l.split()[2]) for l in good if f'-p{port}-decode' in l) for port in range(PORTS)]
        require(per_port == [18*3*MATRIX//PORTS]*PORTS, 'ports do not read equal quarters')
        attention = whole(audit, tensors, jobs)
        code, linear = run(attention)
        require(code == 0 and linear['score_mismatches'] == 0 and linear['plan_rows'] == 144 ==
                linear['shards_equal_to_checkpoint'], 'attention projections differ from the native capture')
        negatives = {}
        # One flipped weight bit in each port's shard of each matrix, layer 10 decode.
        flips = [i for i, l in enumerate(good) if l.startswith('L10-') and l.split()[0].endswith('-decode')]
        require(len(flips) == 3*PORTS, 'mutation set')
        for i in flips:
            code, bad = run(good, flip=i, source=False)
            require(code == 1 and bad['shards_with_mismatch'] == 1, 'undetected weight mutation '+good[i].split()[0])
        negatives['single_bit_flips_detected'] = len(flips)
        for variant in ('swap-gate-up', 'rotate-ports', 'legacy-fused-offsets'):
            code, bad = run(plan(audit, tensors, jobs, variant), source=False)
            require(code == 1 and bad['shards_with_mismatch'] >= len(good)//2, 'undetected addressing error '+variant)
            negatives[variant] = {'shards_with_mismatch': bad['shards_with_mismatch'], 'of': bad['plan_rows']}
    receipt = {'package': PROFILE['package'], 'geometry_sha256': GEOMETRY, 'rom_sha256': audit['rom_sha256'],
               'projection_arena_sha256': PROFILE['arenas'][0]['sha256'],
               'oracle': {'source': 'native llama.cpp Q8_0 scores captured on the KV260 Cortex-A53', **ORACLE},
               'model': 'shard_oracle.c, coded independently of the RTL and its test bench',
               'model_sha256': hashlib.sha256((HERE/'shard_oracle.c').read_bytes()).hexdigest(),
               'ffn_descriptors': 18, 'captured_ffn_positions': positions,
               'shards': {'per_matrix': PORTS, 'bytes': MATRIX//PORTS, 'rows': {'gate': 512, 'up': 512, 'down': 160},
                          'decode_bytes_per_port': per_port}, **result, 'negatives': negatives,
               'attention_projections': {'tensors': len(attention)//2, 'bytes_read': linear['shard_bytes_read']//2,
                                         'scores_compared': linear['scores_compared'], 'score_mismatches': 0},
               'projection_arena_bytes_scored': result['shard_bytes_read']//2+linear['shard_bytes_read']//2}
    if a.legacy_fused:
        equal = 0
        with a.legacy_fused.open('rb') as fused, arena.open('rb') as direct:
            for layer in range(18):
                for k, (role, _, _) in enumerate(ROLES):
                    fused.seek((layer*3+k)*MATRIX)
                    direct.seek(audit['ffn'][str(layer)][role])
                    equal += fused.read(MATRIX) == direct.read(MATRIX)
        require(equal == 54, 'HP2 fused copy differs from the in-place matrices')
        receipt['legacy_fused_copy'] = {'sha256': digest(a.legacy_fused), 'bytes': a.legacy_fused.stat().st_size,
                                        'matrices_equal_to_in_place_bytes': equal, 'bytes_no_longer_duplicated': 54*MATRIX}
    a.receipt.write_text(json.dumps(receipt, indent=2)+'\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
