"""Regression cases for the independent KV260 cycle and timing sanity checks."""
import json
import unittest
from unittest.mock import patch

import check_bw as gate


def short_trace():
    n = 4096
    x0, x1 = gate.expected_halves([n])[n]
    rows = [dict(event='setup', abi=1, id=0x4b484231, features=1, total_bytes=n, unique_bytes=n,
                 allocation_bytes=n, full_window_reads_per_pass=1, tail_bytes=0,
                 caller_clock_hz=200_000_000, fill_ns=1, oracle_ns=1)]
    for rnd in range(4):
        for mode in ((1, 0) if rnd == 2 else (0, 1)):
            lens = [n//2, n//2] if mode else [n, 0]
            xors = [x0, x1] if mode else [x0 ^ x1, 0]
            cycles = max(lens)//16
            rows.append(dict(event='command', round=rnd, mode=mode, index=0, offset=[0, lens[1]],
                             length=lens, bytes=lens, expected_xor=xors, actual_xor=xors, cycles=cycles,
                             status=2, errno=0, driver_ns=3000, ioctl_ns=3500, check_ns=50,
                             **{'pass': True}))
            rows.append(dict(event='pass', round=rnd, mode=mode, warmup=(rnd == 0), logical_bytes=n,
                             unique_bytes=n, commands=1, cycles=cycles, ioctl_ns=3500, driver_ns=3000,
                             check_ns=50, pass_wall_ns=4000))
    return '\n'.join(json.dumps(row) for row in rows).encode()


class CycleGateTests(unittest.TestCase):
    def test_dual_beat_limit_is_per_port(self):
        gate.check_cycle_window(dict(cycles=100, bytes=[1600, 1600], driver_ns=2000), None)
        for sizes in ([1616, 0], [1600, 1616]):
            with self.assertRaisesRegex(ValueError, 'per-port'):
                gate.check_cycle_window(dict(cycles=100, bytes=sizes, driver_ns=2000), None)

    def test_clock_uncertainty_boundary(self):
        gate.check_cycle_window(dict(cycles=101, bytes=[1600, 0], driver_ns=1000), 100_000_000)
        with self.assertRaisesRegex(ValueError, 'driver interval'):
            gate.check_cycle_window(dict(cycles=102, bytes=[1600, 0], driver_ns=1000), 100_000_000)

    @patch.object(gate, 'HEAD_BYTES', 4096)
    def test_calibrated_and_uncalibrated_rate(self):
        trace = short_trace()
        calibrated = gate.check(trace, 200_000_000, b'mock MMCM clock evidence')
        self.assertEqual(calibrated['single']['weighted_hw_GB_s'], 3.2)
        self.assertEqual(calibrated['dual']['weighted_hw_GB_s'], 6.4)
        self.assertIsNone(gate.check(trace)['single']['weighted_hw_GB_s'])
        with self.assertRaisesRegex(ValueError, 'required together'):
            gate.check(trace, 200_000_000)

    @patch.object(gate, 'HEAD_BYTES', 4096)
    def test_impossible_clock_rejected_on_complete_trace(self):
        with self.assertRaisesRegex(ValueError, 'driver interval'):
            gate.check(short_trace(), 50_000_000, b'mock clock')


if __name__ == '__main__':
    unittest.main()
