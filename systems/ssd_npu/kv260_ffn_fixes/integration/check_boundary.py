#!/usr/bin/env python3
"""Exercise contiguous software descriptors while the source keeps offering beats."""

import argparse
import json
import re
import subprocess
from pathlib import Path

from replay import ACT_BYTES, FIXTURES, HERE, ROW_BYTES, digest, from_hex, integer_oracle, rtl_sources


def fixtures():
    for line in (HERE / 'boundary-inputs.sha256').read_text().splitlines():
        expected, name = line.split()
        if digest((HERE / name).read_bytes()) != expected:
            raise ValueError(f'Changed frozen boundary input {name}')
    prefix = FIXTURES / 'over-offer'
    commands = [int(line, 16) for line in (prefix / 'multi.plan').read_text().splitlines()]
    data = from_hex(prefix / 'multi.hex')
    expected = []
    offset = 0
    for command, rows in enumerate(commands):
        end = offset + ACT_BYTES + rows * ROW_BYTES
        act, matrix = data[offset:offset + ACT_BYTES], data[offset + ACT_BYTES:end]
        for row, value in enumerate(integer_oracle(act, matrix)):
            expected.append((command, 1000 * command + row, value))
        offset = (end + 15) // 16 * 16
    if len(data) - offset != 16 * 64:
        raise ValueError('Expected exactly 64 additional offered beats after final descriptor')
    return prefix, len(commands), offset // 16, expected


def compare(name, prefix, commands, beats, expected):
    output = HERE / 'runs' / f'boundary-{name}'
    output.mkdir(parents=True, exist_ok=False)
    rtls = rtl_sources(HERE / name / 'rtl')
    build = output / 'test.vvp'
    cmd = ['iverilog', '-g2012', '-s', 'multi_tb', '-o', str(build), str(prefix / 'multi_tb.sv'),
           *(str(src) for src in rtls)]
    with (output / 'compile.log').open('w') as stream:
        subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT, check=True, timeout=60)
    cases = []
    for stall in (0, 1):
        for idle_gap in (0, 3):
            label = f'stall-{stall}-gap-{idle_gap}'
            trace = output / f'{label}.csv'
            cmd = ['vvp', '-n', str(build), f'+IN={prefix / "multi.hex"}',
                   f'+PLAN={prefix / "multi.plan"}', f'+OUT={trace}', f'+NCMD={commands}',
                   f'+STALL={stall}', f'+GAP={idle_gap}']
            run = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=150)
            (output / f'{label}.log').write_text(run.stdout)
            stamp = dict(seeded_stalls=bool(stall), idle_gap_cycles=idle_gap, simulator_exit=run.returncode)
            if run.returncode == 0:
                reply = re.search(r'PASS commands=(\d+) beats=(\d+)', run.stdout)
                if reply is None or tuple(map(int, reply.groups())) != (commands, beats):
                    raise ValueError(f'Expected a checked terminal summary for {name} {label}')
                observed = [tuple(map(int, line.split(','))) for line in trace.read_text().splitlines()]
                if observed != expected:
                    raise ValueError(f'Independent integer score mismatch in {name} {label}')
                stamp.update(status='pass', row_results=len(observed), exact_beats=beats)
            else:
                fault = re.search(r'command (\d+) final counts index=(\d+) expect=(\d+) beats_in=(\d+)', run.stdout)
                if fault is not None:
                    command, accepted, want, local = map(int, fault.groups())
                    stamp.update(status='command_boundary_failure', command=command, accepted_total=accepted,
                                 expected_total=want, accepted_delta=accepted-want, reported_beats_in=local)
                else:
                    stamp.update(status='other_simulation_failure')
            cases.append(stamp)
    report = {'rtl_sha256': {src.name: digest(src.read_bytes()) for src in rtls}, 'cases': cases}
    (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    print(name, json.dumps(cases))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('candidate', nargs='*', choices=('baseline', 'fix1', 'fix2', 'combo', 'fix2-guarded'))
    args = parser.parse_args()
    prefix, commands, beats, expected = fixtures()
    for candidate in args.candidate or ('baseline', 'fix1', 'fix2', 'combo'):
        compare(candidate, prefix, commands, beats, expected)
