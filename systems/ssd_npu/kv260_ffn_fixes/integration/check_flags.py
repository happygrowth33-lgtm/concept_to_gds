#!/usr/bin/env python3
"""Check sticky projection arithmetic flags without using undefined scores."""

import argparse
import json
import re
import struct
import subprocess
from pathlib import Path

from replay import BASE, FIXTURES, digest, rtl_sources, to_hex, verify_frozen_inputs


def block(half, value):
    return struct.pack('<H32b', half, *([value] * 32))


def malformed_cases():
    zero = block(0, 0)
    return {
        'nonfinite_scale': (block(0x3c00, 0) + zero * 19, block(0x7c00, 0) + zero * 19, 2),
        'single_scaled_term_overflow': (block(0x7bff, 127) + zero * 19,
                                        block(0x7bff, 127) + zero * 19, 1),
        'row_sum_overflow': (block(0x3c00, 127) * 20, block(0x3c00, 127) * 20, 1),
        'same_range_valid_control': (block(0x3c00, 127) * 16 + zero * 4,
                                     block(0x3c00, 127) * 20, 0),
    }


def run(rtl, directory):
    directory.mkdir(parents=True, exist_ok=False)
    bench = (FIXTURES / 'projections_tb.sv').read_text()
    bench = bench.replace('reg accepted;', 'reg accepted;\n    integer want_flags;')
    bench = bench.replace('nbeat = 43', 'if (!$value$plusargs("FLAGS=%d",want_flags)) $fatal(1,"flags");\n        nbeat = 43')
    if bench.count('flags !== 0') != 1:
        raise ValueError('Unexpected frozen scalar bench')
    bench = bench.replace('flags !== 0', 'flags !== want_flags[1:0]')
    bench = bench.replace('$display("PASS rows', '$display("FLAGS actual=%0d",flags);\n        $display("PASS rows')
    derived = directory / 'flag_tb.sv'
    derived.write_text(bench)
    binary = directory / 'flag_tb.vvp'
    cmd = ['iverilog', '-g2012', '-s', 'projections_tb', '-o', str(binary), str(derived),
           *(str(path) for path in rtl_sources(rtl))]
    with (directory / 'compile.log').open('w') as log:
        subprocess.run(cmd, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=60)
    evidence = {}
    for name, (act, weight, expected) in malformed_cases().items():
        inp, out = directory / f'{name}.hex', directory / f'{name}.csv'
        to_hex(inp, act + bytes(8) + weight)
        cmd = ['vvp', str(binary), f'+IN={inp}', f'+OUT={out}',
               '+ROWS=1', f'+BASE={BASE}', '+STALL=1', f'+FLAGS={expected}']
        replay = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        (directory / f'{name}.log').write_text(replay.stdout)
        replay.check_returncode()
        flags = re.search(r'FLAGS actual=(\d+)', replay.stdout)
        if flags is None or int(flags.group(1)) != expected or 'PASS' not in replay.stdout:
            raise ValueError(f'Arithmetic error handling failed in {name}')
        evidence[name] = {'flags': expected, 'stream_sha256': digest(inp.read_bytes())}
    (directory / 'result.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print(f'{len(evidence)} arithmetic flag diagnostics passed in {directory.name}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('rtl', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    verify_frozen_inputs()
    run(args.rtl, args.output)
