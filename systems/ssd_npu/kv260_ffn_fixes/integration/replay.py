#!/usr/bin/env python3
"""Replay fixed positional Gemma gate/up rows against an exact integer Q40 oracle."""

import argparse
import concurrent.futures
import hashlib
import json
import re
import struct
import subprocess
from pathlib import Path


HERE = Path(__file__).resolve().parent
FIXTURES = HERE / 'fixtures'
ROW_BYTES, BLOCK_BYTES, ACT_BYTES, BASE = 680, 34, 688, 37
EXPECTED_ROWS = 4096
RTL_NAMES = ('projections_parallel.v', 'projections.v', 'kv_q8_block.v')
SEEDS = tuple(246353424 + 7919 * i for i in range(4))


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def verify_frozen_inputs():
    for line in (HERE / 'own-inputs.sha256').read_text().splitlines():
        expected, name = line.split()
        if digest((HERE / name).read_bytes()) != expected:
            raise ValueError(f'Changed frozen input {name}')


def from_hex(path):
    return b''.join(bytes.fromhex(line)[::-1] for line in path.read_text().splitlines())


def to_hex(path, payload):
    data = payload + bytes(-len(payload) % 16)
    path.write_text(''.join(data[i:i + 16][::-1].hex() + '\n' for i in range(0, len(data), 16)))


def unpack_blocks(data):
    for sign_bits, *values in struct.iter_unpack('<H32b', data):
        exponent = (sign_bits >> 10) & 31
        if exponent == 31:
            raise ValueError('Only finite scales belong to this numeric oracle')
        mantissa = (sign_bits & 1023) + (1024 if exponent else 0)
        yield (max(exponent, 1), -mantissa if sign_bits & 32768 else mantissa, values)


def integer_oracle(activation, weights):
    activ = tuple(unpack_blocks(activation[:ROW_BYTES]))
    for begin in range(0, len(weights), ROW_BYTES):
        row = weights[begin:begin + ROW_BYTES]
        score = 0
        for (ae, am, av), (we, wm, wv) in zip(activ, unpack_blocks(row), strict=True):
            dot = sum(a * w for a, w in zip(av, wv, strict=True))
            signed = dot * am * wm
            shift = ae + we - 10
            score += signed << shift if shift >= 0 else signed >> -shift
        if not -(1 << 63) <= score < (1 << 63):
            raise ValueError('Numeric oracle received overflowing fixture')
        yield score


def fixture():
    raw = from_hex(FIXTURES / 'ffn.hex')
    act, weights = raw[:ACT_BYTES], raw[ACT_BYTES:]
    if len(weights) != EXPECTED_ROWS * ROW_BYTES or any(act[ROW_BYTES:]):
        raise ValueError('Gemma gate/up dimensions or activation tail mismatch')
    gold = list(integer_oracle(act, weights))
    return act, weights, gold


def rtl_sources(directory):
    selected = tuple((directory / name).resolve(strict=True) for name in RTL_NAMES)
    extras = tuple(path.resolve(strict=True) for path in sorted(directory.glob('*.v')) if path.name not in RTL_NAMES)
    return selected + extras


def compile_and_replay(args):
    lanes, rtls, output, act, weights, gold = args
    directory = output / f'x{lanes}'
    directory.mkdir(parents=True, exist_ok=False)
    build = directory / 'obj'
    verilator = ['verilator', '--binary', '--timing', '-Wno-fatal', '--top-module', 'parallel_tb',
                 f'-GLANES={lanes}', '--Mdir', str(build), str(FIXTURES / 'parallel_tb.sv'),
                 *(str(path) for path in rtls)]
    with (directory / 'compile.log').open('w') as log:
        subprocess.run(verilator, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=120)
    shard = len(gold) // lanes
    per_shard_bytes = shard * ROW_BYTES
    streams = []
    for lane in range(lanes):
        segment = weights[lane * per_shard_bytes:(lane + 1) * per_shard_bytes]
        path = directory / f'fixture.{lane}.hex'
        to_hex(path, act + segment)
        streams.append(path)

    results = []
    for stall in (0, 1):
        prefix = directory / f'stall-{stall}'
        for lane, path in enumerate(streams):
            Path(f'{prefix}.{lane}.hex').symlink_to(path.name)
        run = subprocess.run([str(build / 'Vparallel_tb'), f'+PREFIX={prefix}',
                              f'+SHARD={shard}', f'+STALL={stall}'],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
        (directory / f'stall-{stall}.log').write_text(run.stdout)
        run.check_returncode()
        summary = re.search(r'PASS lanes=(\d+) cycles=(\d+) peak_concurrent_results=(\d+)', run.stdout)
        if summary is None or int(summary.group(1)) != lanes:
            raise ValueError(f'No completed simulation at width {lanes} stall {stall}')
        data = []
        ordered_trace = []
        for lane in range(lanes):
            path = Path(f'{prefix}.{lane}.csv')
            trace = [tuple(map(int, line.split(','))) for line in path.read_text().splitlines()]
            offset = lane * shard
            values = [score for _, score, _ in trace]
            if values != gold[offset:offset + shard]:
                raise ValueError(f'Signed Q40 mismatch under {prefix} at lane {lane}')
            if [index for index, _, _ in trace] != list(range(BASE + offset, BASE + offset + shard)):
                raise ValueError(f'Address continuity mismatch under {prefix} at lane {lane}')
            clocks = [clk for _, _, clk in trace]
            if sorted(set(clocks)) != clocks:
                raise ValueError(f'Invalid accepted time sequence under {prefix} at lane {lane}')
            record = re.search(rf'lane={lane} rows=(\d+) beats=(\d+) first=(\d+) last=(\d+)', run.stdout)
            beats = (ACT_BYTES + per_shard_bytes + 15) // 16
            if record is None or tuple(map(int, record.groups())) != (shard, beats, clocks[0], clocks[-1]):
                raise ValueError(f'Counter or timestamp mismatch under {prefix} at lane {lane}')
            data.append({'rows': shard, 'beats': beats, 'first_cycle': clocks[0], 'last_cycle': clocks[-1],
                         'trace_sha256': digest(path.read_bytes())})
            ordered_trace.extend(trace)
        wall_cycles = int(summary.group(2))
        if max(port['last_cycle'] for port in data) + 1 != wall_cycles:
            raise ValueError('Expected completion one cycle after final output')
        stream_bytes = sum(port['beats'] * 16 for port in data)
        results.append({'lanes': lanes, 'seeded_stalls': bool(stall), 'seed_by_lane': list(SEEDS[:lanes]),
                        'cycles': wall_cycles, 'stream_bytes': stream_bytes,
                        'useful_input_bytes_per_cycle': stream_bytes / wall_cycles,
                        'lane_width_fraction': stream_bytes / (lanes * 16 * wall_cycles),
                        'peak_concurrent_rows': int(summary.group(3)), 'q40_rows_verified': len(ordered_trace),
                        'q40_values_sha256': digest(b''.join(struct.pack('<q', row[1]) for row in ordered_trace)),
                        'lane_stats': data})
    return results


def directed(rtls, output):
    build = output / 'directed.vvp'
    cmd = ['iverilog', '-g2012', '-s', 'projections_tb', '-o', str(build),
           str(FIXTURES / 'projections_tb.sv'), *(str(f) for f in rtls)]
    with (output / 'directed-compile.log').open('w') as stream:
        subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT, check=True, timeout=60)
    signed = from_hex(FIXTURES / 'signed_stalled_odd.hex')
    selected = signed[ACT_BYTES:ACT_BYTES + 7 * ROW_BYTES]
    tests = {'odd_signed': (signed[:ACT_BYTES], selected, 7),
             'empty': (signed[:ACT_BYTES], b'', 0),
             'zero_activation': (bytes(ACT_BYTES), selected[:ROW_BYTES], 1)}
    evidence = {}
    for name, (act, weights, count) in tests.items():
        inp, out = output / f'{name}.hex', output / f'{name}.csv'
        to_hex(inp, act + weights)
        log = subprocess.check_output(['vvp', str(build), f'+IN={inp}', f'+OUT={out}',
                                       f'+ROWS={count}', f'+BASE={BASE}', '+STALL=1'], text=True, timeout=60)
        (output / f'{name}.log').write_text(log)
        values = [tuple(map(int, line.split(','))) for line in out.read_text().splitlines()]
        if ([r[0] for r in values] != list(range(BASE, BASE + count))
                or [r[1] for r in values] != list(integer_oracle(act, weights)) or 'PASS' not in log):
            raise ValueError(f'Directed diagnostic failed {name}')
        evidence[name] = dict(rows=count, trace_sha256=digest(out.read_bytes()))
    return evidence


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('rtl', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--lanes', nargs='+', type=int, choices=(1, 2, 4), default=(1, 2, 4))
    args = parser.parse_args()
    verify_frozen_inputs()
    act, weights, gold = fixture()
    rtls = rtl_sources(args.rtl)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    jobs = [(lanes, rtls, output, act, weights, gold) for lanes in args.lanes]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        runs = [item for group in pool.map(compile_and_replay, jobs) for item in group]
    out = {'rtl_sha256': {src.name: digest(src.read_bytes()) for src in rtls},
           'activation_sha256': digest(act[:ROW_BYTES]), 'gemma_weight_sha256': digest(weights),
           'function': 'actual layer-0 gate/up linear rows, Q40 signed floor per block',
           'runs': runs, 'directed_cases': directed(rtls, output)}
    (output / 'result.json').write_text(json.dumps(out, indent=2) + '\n')
    print(json.dumps({'candidate': output.name,
                      'cycle_count': [(r['lanes'], r['seeded_stalls'], r['cycles']) for r in runs],
                      'verified_real_rows': sum(r['q40_rows_verified'] for r in runs)}, indent=2))


if __name__ == '__main__':
    main()
