#!/usr/bin/env python3
"""Check physical bandwidth JSONL and aggregate exact verified bytes over elapsed intervals."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics

HEAD_BYTES = 178257920
MASK = 0xffffffff


def require(condition, message):
    if not condition:
        raise ValueError(message)


def expected_halves(sizes):
    # Independent CPU model, evaluated once for each distinct prefix of the allocation.
    stops = {n // 4 for size in sizes for n in (size, size // 2)}
    prefix = {0: 0}
    previous = xor = 0
    for end in sorted(stops):
        for i in range(previous, end):
            x = (i + 0x4b484231) & MASK
            x = ((x ^ (x >> 16)) * 0x85ebca6b) & MASK
            x = ((x ^ (x >> 13)) * 0xc2b2ae35) & MASK
            xor ^= x ^ (x >> 16)
        prefix[end] = xor
        previous = end
    return {n: [prefix[n // 8], prefix[n // 8] ^ prefix[n // 4]] for n in sizes}


def check_cycle_window(command, verified_fabric_hz):
    # Each of the two independent 128-bit R channels accepts at most one beat per clock.
    cycles = command['cycles']
    require(type(cycles) is int and 0 < cycles <= MASK, 'invalid PL cycle counter')
    require(max(command['bytes']) <= 16 * cycles, 'impossible per-port bytes per PL cycle')
    if verified_fabric_hz is not None:
        # The driver wall brackets launch and result capture. Allow 1% uncertainty in
        # the independently established counter clock. Use integer math at the boundary.
        require(cycles * 10**9 * 100 <= command['driver_ns'] * verified_fabric_hz * 101,
                'PL cycle window exceeds measured driver interval at verified fabric clock')


def check(raw, verified_fabric_hz=None, clock_evidence=None):
    require((verified_fabric_hz is None) == (clock_evidence is None),
            'verified fabric frequency and independent clock evidence are required together')
    if verified_fabric_hz is not None:
        require(type(verified_fabric_hz) is int and 0 < verified_fabric_hz <= 10**9 and clock_evidence,
                'invalid verified fabric frequency or empty clock evidence')
    rows = iter([json.loads(line) for line in raw.splitlines() if line.strip()])
    setup = next(rows)
    require(setup['event'] == 'setup' and setup['abi'] == 1, 'bad setup or ABI')
    require((setup['id'], setup['features']) in ((0x4b484231, 1), (0x4b484331, 3)), 'unexpected image')
    require(setup['total_bytes'] == HEAD_BYTES, 'wrong logical pass size')
    size = min(HEAD_BYTES, setup['allocation_bytes'])
    require(size == setup['unique_bytes'] and size >= 4096 and size % 32 == 0, 'bad DMA window')
    full, tail = divmod(HEAD_BYTES, size)
    require((setup['full_window_reads_per_pass'], setup['tail_bytes']) == (full, tail), 'wrong window count')
    lengths = [size] * full + ([tail] if tail else [])
    halves = expected_halves(set(lengths))
    hz = setup['caller_clock_hz']
    require(hz is None or type(hz) is int and 0 < hz <= 10**9, 'invalid clock')
    measurements = [[], []]
    for rnd in range(4):
        for mode in ((1, 0) if rnd == 2 else (0, 1)):
            cycles = ioctl = driver = checked = 0
            for index, n in enumerate(lengths):
                c = next(rows)
                require((c['event'], c['round'], c['mode'], c['index']) ==
                        ('command', rnd, mode, index), 'missing, reordered or duplicate command')
                l0, l1 = halves[n]
                checksums = [l0, l1] if mode else [l0 ^ l1, 0]
                lens = [n // 2, n // 2] if mode else [n, 0]
                require(c['offset'] == [0, lens[1]] and c['length'] == lens and c['bytes'] == lens,
                        'issued or transferred range mismatch')
                require(c['actual_xor'] == c['expected_xor'] == checksums, 'independent checksum mismatch')
                require(c['pass'] is True and c['errno'] == 0 and c['status'] & 7 == 2 and
                        0 < c['cycles'] <= MASK and 0 < c['driver_ns'] <= c['ioctl_ns'] and
                        c['check_ns'] >= 0, 'failed command or timing')
                check_cycle_window(c, verified_fabric_hz)
                cycles += c['cycles']
                ioctl += c['ioctl_ns']
                driver += c['driver_ns']
                checked += c['check_ns']
            p = next(rows)
            require((p['event'], p['round'], p['mode'], p['warmup']) == ('pass', rnd, mode, rnd == 0),
                    'pass identity mismatch')
            require((p['logical_bytes'], p['unique_bytes'], p['commands'], p['cycles'], p['ioctl_ns'],
                     p['driver_ns'], p['check_ns']) == (HEAD_BYTES, size, len(lengths), cycles, ioctl,
                                                          driver, checked), 'pass counters mismatch')
            require(p['pass_wall_ns'] >= ioctl + checked, 'pass boundary mismatch')
            if rnd:
                measurements[mode].append(p)
    require(next(rows, None) is None, 'extra records')
    summary = []
    for group in measurements:
        b = HEAD_BYTES * len(group)
        cyc = sum(p['cycles'] for p in group)
        summary.append(dict(rounds=len(group), weighted_verified_wall_GB_s=b/sum(p['pass_wall_ns'] for p in group),
                            weighted_ioctl_GB_s=b/sum(p['ioctl_ns'] for p in group),
                            weighted_driver_GB_s=b/sum(p['driver_ns'] for p in group),
                            weighted_bytes_per_cycle=b/cyc, weighted_hw_GB_s=(b/cyc*verified_fabric_hz/1e9
                                if verified_fabric_hz is not None else None)))
    ratio = [a['pass_wall_ns']/b['pass_wall_ns'] for a, b in zip(*measurements)]
    return dict(trace_sha256=hashlib.sha256(raw).hexdigest(), logical_bytes_per_pass=HEAD_BYTES,
                unique_bytes=size, full_window_reads_per_pass=full, tail_bytes=tail, caller_clock_hz=hz,
                verified_fabric_hz=verified_fabric_hz,
                clock_evidence_sha256=hashlib.sha256(clock_evidence).hexdigest() if clock_evidence else None,
                driver_window_tolerance_pct=1 if verified_fabric_hz is not None else None,
                setup_fill_ns=setup['fill_ns'], setup_oracle_ns=setup['oracle_ns'],
                single=summary[0], dual=summary[1], paired_wall_speedup=ratio,
                median_paired_wall_speedup=statistics.median(ratio))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--verified-fabric-hz', type=int, help='frequency independently verified for this board run and loaded image')
    parser.add_argument('--clock-evidence', type=Path, help='archived source-clock measurement and MMCM ratio evidence used to establish that frequency')
    args = parser.parse_args()
    try:
        evidence = args.clock_evidence.read_bytes() if args.clock_evidence else None
        print(json.dumps(check(args.trace.read_bytes(), args.verified_fabric_hz, evidence), indent=2))
    except (StopIteration, KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, 'invalid bandwidth evidence: ' + str(error) + '\n')
