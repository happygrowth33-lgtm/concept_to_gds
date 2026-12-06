#!/usr/bin/env python3
"""Independent whole gate/up prefill comparison for one stream and 8 activations."""

import argparse
import concurrent.futures
import json
import re
import struct
import subprocess
from pathlib import Path

from replay import ACT_BYTES, BASE, EXPECTED_ROWS, FIXTURES, HERE, ROW_BYTES, digest, integer_oracle, to_hex


def frozen_prefill(n):
    for line in (HERE / 'prefill-inputs.sha256').read_text().splitlines():
        expected, name = line.split()
        if digest((HERE / name).read_bytes()) != expected:
            raise ValueError(f'Changed frozen prefill input {name}')
    root = FIXTURES / 'fix3-prefill'
    quantized = (root / 'activations.q8').read_bytes()
    weights = (root / 'weights.q8').read_bytes()
    stored = (root / 'expected.q40le').read_bytes()
    acts = [quantized[start:start + ROW_BYTES] for start in range(0, n * ROW_BYTES, ROW_BYTES)]
    want = [list(integer_oracle(act, weights)) for act in acts]
    regenerated = b''.join(struct.pack('<q', value) for token in want for value in token)
    if regenerated != stored[:n * EXPECTED_ROWS * 8]:
        raise ValueError('Independently built exact oracle disagrees with real prefill qualification')
    return acts, weights, want, digest(regenerated)


def invoke(cmd, log):
    with log.open('w') as log_file:
        subprocess.run(cmd, stdout=log_file, stderr=subprocess.STDOUT, check=True, timeout=180)
    return log.read_text()


def baseline_case(item):
    idx, directory, binary, act, weights, want = item
    case = directory / f'token-{idx}'
    case.mkdir()
    to_hex(case / 'input.0.hex', act + bytes(ACT_BYTES - ROW_BYTES) + weights)
    runs = []
    for stall in (0, 1):
        prefix = case / f'stall-{stall}'
        Path(f'{prefix}.0.hex').symlink_to('input.0.hex')
        log = invoke([str(binary), f'+PREFIX={prefix}', f'+SHARD={EXPECTED_ROWS}', f'+STALL={stall}'],
                     case / f'stall-{stall}.log')
        out = Path(f'{prefix}.0.csv')
        decoded = [tuple(map(int, line.split(','))) for line in out.read_text().splitlines()]
        if [index for index, _, _ in decoded] != list(range(BASE, BASE+EXPECTED_ROWS)):
            raise ValueError(f'Repeated scalar row order mismatch {idx}/{stall}')
        if [score for _, score, _ in decoded] != want:
            raise ValueError(f'Repeated scalar Q40 mismatch {idx}/{stall}')
        summary = re.search(r'PASS lanes=1 cycles=(\d+)', log)
        counter = re.search(r'lane=0 rows=(\d+) beats=(\d+) first=(\d+) last=(\d+)', log)
        if summary is None or counter is None:
            raise ValueError('Unfinished repeated scalar fixture')
        cycles = int(summary.group(1))
        if tuple(map(int, counter.groups())) != (EXPECTED_ROWS, 174123, decoded[0][2], cycles - 1):
            raise ValueError('Invalid repeated scalar counters')
        runs.append({'token_index': idx, 'seeded_stalls': bool(stall), 'cycles': cycles,
                     'weight_beats': 174080, 'act_beats': 43, 'rows': EXPECTED_ROWS,
                     'trace_sha256': digest(out.read_bytes())})
    return runs


def batch_case(data, lanes, rtls, out, precompiled):
    acts, weights, want, oracle_hash = data
    out.mkdir()
    build = out / 'obj'
    bench = FIXTURES / 'prefill_tb.sv'
    if precompiled is None:
        invoke(['verilator', '--binary', '--timing', '-Wno-fatal', '--top-module', 'prefill_tb',
                f'-GLANES={lanes}', '-GMAX_BATCH=8', '--Mdir', str(build), str(bench),
                *(str(src) for src in rtls)], out / 'compile.log')
    else:
        build = precompiled / f'lane-{lanes}' / 'obj'
    simulator = build / 'Vprefill_tb'
    payload = b''.join(act + bytes(ACT_BYTES - ROW_BYTES) for act in acts) + weights
    inp = out / 'input.hex'
    to_hex(inp, payload)
    runs = []
    for stall in (0, 1):
        csv = out / f'stall-{stall}.csv'
        log = invoke([str(simulator), f'+IN={inp}', f'+OUT={csv}', f'+BATCH={len(acts)}',
                      f'+ROWS={EXPECTED_ROWS}', f'+STALL={stall}'], out / f'stall-{stall}.log')
        summary = next(line for line in log.splitlines() if line.startswith('PASS '))
        counters = {k: int(v) for k, v in re.findall(r'(\w+)=(\d+)', summary)}
        by_token = [[None] * EXPECTED_ROWS for _ in acts]
        commit_order = []
        for line in csv.read_text().splitlines():
            row_id, tok, value, clock, lane = map(int, line.split(','))
            row = row_id - BASE
            if (not 0 <= tok < len(acts) or not 0 <= row < EXPECTED_ROWS
                    or not 0 <= lane < lanes or not 0 < clock <= counters['cycles']):
                raise ValueError('Invalid real-prefill row trace')
            if by_token[tok][row] is not None:
                raise ValueError(f'Duplicate prefill output ({tok},{row})')
            by_token[tok][row] = value
            commit_order.append((row, tok))
        if by_token != want or commit_order != sorted(commit_order):
            raise ValueError('Recorded shape, exact Q40 values or order diverged from frozen real prefill oracle')
        if (counters['act_beats'], counters['weight_beats'], counters['outputs']) != (
                len(acts) * 43, 174080, len(acts) * EXPECTED_ROWS):
            raise ValueError('Unexpected physical stream accounting in candidate')
        runs.append({'token_lanes': lanes, 'batch': len(acts), 'seeded_stalls': bool(stall), **counters,
                     'packed_trace_sha256': digest(csv.read_bytes()), 'expected_global_q40_sha256': oracle_hash,
                     'simulator_sha256': digest(simulator.read_bytes())})
    return runs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=('baseline', 'candidate'))
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--batch', type=int, choices=range(1, 9), default=8)
    parser.add_argument('--token-lanes', type=int, nargs='+', choices=(1, 4, 8), default=(1, 4, 8))
    parser.add_argument('--precompiled', type=Path)
    args = parser.parse_args()
    target = args.output.resolve()
    target.mkdir(parents=True, exist_ok=False)
    source = args.source.resolve()
    acts, weights, want, oracle_hash = frozen_prefill(args.batch)
    if args.mode == 'baseline':
        jobs = [(idx, target, source, act, weights, gold) for idx, (act, gold) in enumerate(zip(acts, want))]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            runs = [trial for item in pool.map(baseline_case, jobs) for trial in item]
        batches = []
        for stall in (False, True):
            subset = [r for r in runs if r['seeded_stalls'] == stall]
            batches.append({'token_lanes': 1, 'batch': args.batch, 'seeded_stalls': stall,
                            'cycles': sum(r['cycles'] for r in subset), 'weight_beats': 174080 * args.batch,
                            'act_beats': 43 * args.batch, 'outputs': EXPECTED_ROWS * args.batch})
        provenance = {'scalar_binary_sha256': digest(source.read_bytes())}
    else:
        rtls = tuple(sorted(path for path in source.iterdir() if path.suffix in ('.sv', '.v')))
        if not rtls:
            raise ValueError('No immutable candidate sources')
        provenance = {'candidate_rtl_sha256': {path.name: digest(path.read_bytes()) for path in rtls},
                      'candidate_bench_sha256': digest((FIXTURES / 'prefill_tb.sv').read_bytes())}
        precompiled = args.precompiled.resolve() if args.precompiled else None
        if precompiled:
            built = json.loads((precompiled / 'result.json').read_text())
            if any(built[k] != v for k, v in provenance.items()):
                raise ValueError('Precompiled build source or testbench hashes differ')
            hashes = {r['token_lanes']: r['simulator_sha256'] for r in built['batches']}
            for lanes in args.token_lanes:
                binary = precompiled / f'lane-{lanes}' / 'obj' / 'Vprefill_tb'
                if digest(binary.read_bytes()) != hashes[lanes]:
                    raise ValueError('Precompiled batch simulator hash differs')
        batches = [run for lanes in args.token_lanes for run in
                   batch_case((acts, weights, want, oracle_hash), lanes, rtls, target / f'lane-{lanes}', precompiled)]
        runs = []
    evidence = {'scope': 'first real storage-prefill positions, complete layer0 gate+up, one input port',
                'host_clock_or_board_included': False, 'oracle_sha256': oracle_hash, **provenance,
                'runs': runs, 'batches': batches}
    (target / 'result.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print(json.dumps(batches, indent=2))


if __name__ == '__main__':
    main()
