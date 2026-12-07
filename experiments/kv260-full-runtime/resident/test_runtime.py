"""Directed checks of the actual finite-delivery loop and Linux receipt parser."""
import struct
import unittest
from unittest.mock import Mock
from runtime import PhysicalBackend, deliver


class TestResident(unittest.TestCase):
    def setUp(self):
        self.v = Mock()
        self.v.tokenize.return_value = [2, 9, 12]
        self.v.piece.side_effect = lambda x: bytes([x])
        self.v.lib.res_eog.side_effect = lambda h, x: x == 1
        self.e = Mock()
        self.e.begin.return_value = {}

    def test_gather_feedback_eog(self):
        self.e.token.side_effect = [(None, {}), (None, {}), (35, {}), (1, {})]
        events = []
        result = deliver(self.v, self.e, '', 8, 5, events.append)
        self.assertEqual((result[1], result[2], result[4]), ([35], '23', True))
        self.assertEqual([e['input'] for e in events[1:]], [2, 9, 12, 35])
        self.assertEqual([e['gather'] for e in events[1:]], [False, False, True, True])
        self.assertEqual([e['position'] for e in events[1:]], list(range(4)))

    def test_output_cap_before_submit(self):
        for limit, epoch in [(-1, 7), (0, 7), (2047, 7), (1, 0), (1, 65536)]:
            with self.assertRaises(ValueError):
                deliver(self.v, self.e, '', limit, epoch, lambda e: None)
        self.e.begin.assert_not_called()

    def test_warmup_winner_rejected(self):
        self.e.token.return_value = (9, {})
        with self.assertRaisesRegex(ValueError, 'gather state'):
            deliver(self.v, self.e, '', 1, 7, lambda e: None)
        self.v.piece.assert_not_called()

    def test_driver_result_and_fence(self):
        d = PhysicalBackend.__new__(PhysicalBackend)
        d._quiet = Mock()
        good = [10, 1, 22, 636, 636, 0, 17, 636]
        for idx, bad in [(0, 14), (0, 11), (1, 0), (2, 262144), (3, 635),
                         (4, 635), (5, 1), (6, 0)]:
            values = good.copy()
            values[idx] = bad
            d._call = lambda dr, c, b: bytes(16) + struct.pack('<8I', *values)
            with self.assertRaisesRegex(ValueError, 'command receipt'):
                d.token(7, 2, 0, True)
        d._call = lambda dr, c, b: bytes(16) + struct.pack('<8I', *good)
        got, receipt = d.token(7, 2, 0, True)
        self.assertEqual((got, receipt['cycles']), (22, 17))
        d._quiet.assert_called_once()

    def test_partial_busy_fence(self):
        d = PhysicalBackend.__new__(PhysicalBackend)
        for raw in [[1, 3, 0, 1], [0, 2, 0, 1], [2, 3, 1, 1], [2, 3, 0, 0]]:
            d._call = lambda dr, c, b: struct.pack('<4I', *raw)
            with self.assertRaisesRegex(ValueError, 'in-flight'):
                d._quiet()


if __name__ == '__main__':
    unittest.main()
