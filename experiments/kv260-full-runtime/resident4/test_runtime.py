"""Directed checks of the four-port package: delivery loop, admission, cross-loading and fail-closed paths.

Run from this directory: python3 -m unittest -v test_runtime
"""
import errno
import hashlib
import importlib.util
import io
import json
import struct
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import generate
import rom
import runtime
from runtime import (ARENA_BYTES, GEOMETRY, HW, IMMUTABLE_MASK, INFO_FORMAT, LINUX, PROFILE, ROM,
                     PhysicalBackend, check_info, deliver)

HERE = Path(__file__).resolve().parent
LEGACY = HERE.parent/'resident'
spec = importlib.util.spec_from_file_location('legacy_runtime', LEGACY/'runtime.py')
legacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy)

# Legacy files as pinned by the HP2 package's own receipts. This package must not change them.
LEGACY_PINS = {
    'runtime.py': '42069ddc5c8f6787a6dcf2f12980ba9d4068e8617ec4000078bb8edca3463fe5',
    'arena-contract.json': '76a7af6adf32bb2c65c4cebb9de95cd09cfe5d8e6a81443c1e671320e88a67ba',
    'driver/gde1.h': '627dbd6ea7c40909c88bf7c2e9484ea7ecea906386325ef3070c6f476018623d',
    'driver/gde1.c': 'cfe39aa4bdde8285b8fd68d764ab737cc068cfac3e1eefabccd85da33b3aa3f5',
    'driver/geometry.h': 'd850849ee8ad7ed993cf1865d5ace9550f80dfa87320d1384d8f4525235ef265',
    'driver/command.inc': 'abfa0aad541af8ae1001677bd2425753182fbcc6d0a5dbe8653e1f7913c0be39',
    'driver/staging.inc': '9abd60f39df3ae33dc2a3f437548f76f7c33974a64bcf33a83e9ca158b2cae4e',
}


def good_info(**changes):
    words = [LINUX['abi'], HW['device_id'], HW['profile_id'], HW['op_mask'], 0, 1, HW['context'], LINUX['load_max'],
             HW['warmup_retire'], HW['gather_retire'], ARENA_BYTES[3], ARENA_BYTES[4], ARENA_BYTES[5],
             HW['op_mask'], IMMUTABLE_MASK, 0, *ARENA_BYTES, 1]
    for index, value in changes.items():
        words[int(index[1:])] = value
    return (*words, bytes.fromhex(GEOMETRY), bytes.fromhex(ROM['sha256']))


def deck_file(tmp):
    rom.emit(Path(tmp))
    return Path(tmp)/'deck.json'


class Delivery(unittest.TestCase):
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
        good = [10, 1, 22, 545, 545, 0, 17, 545]
        for idx, bad in [(0, 14), (0, 11), (1, 0), (2, 262144), (3, 544), (4, 544), (5, 1), (6, 0)]:
            values = good.copy()
            values[idx] = bad
            d._call = lambda dr, c, b: bytes(16) + struct.pack('<8I', *values)
            with self.assertRaisesRegex(ValueError, 'command receipt'):
                d.token(7, 2, 0, True)
        d._call = lambda dr, c, b: bytes(16) + struct.pack('<8I', *good)
        self.assertEqual(d.token(7, 2, 0, True)[0], 22)
        d._quiet.assert_called_once()

    def test_partial_busy_fence(self):
        d = PhysicalBackend.__new__(PhysicalBackend)
        for raw in [[1, 3, 0, 1], [0, 2, 0, 1], [2, 3, 1, 1], [2, 3, 0, 0]]:
            d._call = lambda dr, c, b: struct.pack('<4I', *raw)
            with self.assertRaisesRegex(ValueError, 'in-flight'):
                d._quiet()


class Admission(unittest.TestCase):
    def test_pinned_identity(self):
        self.assertEqual(GEOMETRY, '482648fbe38d845091225d5c99dda747f7bc29d72afc26e60ddd7846ce6dcadc')
        self.assertEqual((sum(ARENA_BYTES), IMMUTABLE_MASK, ARENA_BYTES[6]), (397830672, 0x4e, 16))
        self.assertEqual(sum(a['bytes'] for a in PROFILE['arenas'] if a['access'] == 'read_only'), 289212928)
        self.assertEqual(struct.calcsize(INFO_FORMAT), 160)
        check_info(good_info())

    def test_every_info_field_is_binding(self):
        legacy_arena7 = PROFILE['refused_legacy']['arena7_bytes']
        mutations = [('w0', 1), ('w1', 0x47444502), ('w2', 0x01080000), ('w2', 0x01080003), ('w3', 0x171e), ('w4', 1),
                     ('w5', 0), ('w6', 256), ('w7', 4096), ('w8', 632), ('w9', 636), ('w10', 0), ('w11', 0),
                     ('w12', 524288), ('w13', 0xfffe), ('w14', 0xce), ('w15', IMMUTABLE_MASK),
                     ('w22', legacy_arena7), ('w22', 0), ('w23', 0)]
        mutations += [('w3', HW['op_mask'] ^ (1 << bit)) for bit in range(32)]
        mutations += [(f'w{16+k}', ARENA_BYTES[k]+4096) for k in range(7)]
        for index, value in mutations:
            with self.assertRaisesRegex(ValueError, 'physical image'):
                check_info(good_info(**{index: value}))
        info = list(good_info())
        for slot, other in ((24, bytes.fromhex('1104d75e7e280566fa5beb4e93bcba52399a430ed9ba720daf8ff6149abf7aa8')),
                            (24, bytes.fromhex('bb13291aa503f69fe24be08556505ad81cd58f9a994e279ba963606ed8cb65e0')),
                            (24, hashlib.sha256(b'other geometry').digest()),
                            (25, bytes.fromhex(PROFILE['refused_legacy']['rom_sha256'][0]))):
            changed = info.copy()
            changed[slot] = other
            with self.assertRaisesRegex(ValueError, 'different ROM or arena geometry'):
                check_info(tuple(changed))

    def test_rejected_device_is_never_staged(self):
        """An unapproved device (the only kind that exists today) sees INFO and nothing else."""
        for changes in ({'w5': 0, 'w23': 0}, {'w23': 0}, {'w22': 75202560}, {'w0': 1}):
            calls = []
            with ExitStack() as stack, patch('os.open', return_value=21), patch('os.close') as close, \
                    patch.object(PhysicalBackend, '_call', side_effect=lambda d, i, p: calls.append(i)), \
                    patch.object(PhysicalBackend, '_info', return_value=good_info(**changes)), \
                    patch.object(Path, 'read_text', side_effect=AssertionError('staged a rejected device')):
                with ExitStack() as handles, self.assertRaisesRegex(ValueError, 'physical image'):
                    PhysicalBackend(Path('unused'), handles)
                close.assert_called_once_with(21)
            self.assertEqual(calls, [])

    def test_staging_skips_reserved_arena_and_binds_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            small = {'projections': b'p'*40, 'vectors': b'v'*24, 'head': b'h'*56, 'rope': b'r'*32}
            arenas = []
            for a in PROFILE['arenas']:
                record = dict(a)
                if a['access'] == 'read_only':
                    (tmp/a['name']).write_bytes(small[a['name']])
                    record.update(bytes=len(small[a['name']]), sha256=hashlib.sha256(small[a['name']]).hexdigest(),
                                  source=a['name'])
                arenas.append(record)
            fixed = [{k: v for k, v in a.items() if k != 'source'} for a in arenas]
            manifest = {'package': PROFILE['package'], 'geometry_sha256': GEOMETRY,
                        'model_sha256': PROFILE['model_sha256'], 'arenas': arenas}
            loads, state = [], {'done': False}

            def call(self, direction, index, packed):
                if index == 1:
                    loads.append(struct.unpack('<4IQ', packed)[:3])
                return bytearray(struct.pack('<4I', 0, 1, 0, 1))

            def info(self):
                return good_info(w15=IMMUTABLE_MASK if loads else 0)

            def build(doc):
                (tmp/'arenas.json').write_text(json.dumps(doc))
                with patch('os.open', return_value=21), patch('os.close'), patch.object(runtime, 'ARENAS', fixed), \
                        patch.object(PhysicalBackend, '_call', call), patch.object(PhysicalBackend, '_info', info), \
                        ExitStack() as handles:
                    return PhysicalBackend(tmp/'arenas.json', handles)

            backend = build(manifest)
            self.assertEqual([l[0] for l in loads], [1, 2, 3, 6])
            self.assertEqual(backend.loaded_bytes, 152)
            for broken, message in (({**manifest, 'package': None}, 'unrecognized arena manifest'),
                                    ({**manifest, 'geometry_sha256': '0'*64}, 'unrecognized arena manifest'),
                                    ({**manifest, 'arenas': arenas[:6]+[{**arenas[6], 'bytes': 75202560}]}, 'metadata'),
                                    ({**manifest, 'arenas': arenas[:6]+[{**arenas[6], 'source': str(tmp/'rope')}]},
                                     'host source')):
                loads.clear()
                with self.assertRaisesRegex(ValueError, message):
                    build(broken)
                self.assertNotIn(7, [l[0] for l in loads])


class CrossLoading(unittest.TestCase):
    """Same hardware ID, profile ID, mask and counts in both packages; neither side may accept the other."""

    def test_legacy_package_is_untouched(self):
        for name, want in LEGACY_PINS.items():
            self.assertEqual(hashlib.sha256((LEGACY/name).read_bytes()).hexdigest(), want, name)
        self.assertEqual(legacy.CONTRACT['arenas'][6]['bytes'], 75202560)
        self.assertEqual(legacy.NATIVE_PROFILE, HW['profile_id'])
        self.assertEqual(legacy.NATIVE_MASK, HW['op_mask'])
        self.assertEqual(legacy.PROFILES[legacy.NATIVE_PROFILE][1:], (HW['warmup_retire'], HW['gather_retire']))

    def test_legacy_runtime_refuses_four_port_rom(self):
        with tempfile.TemporaryDirectory() as tmp:
            deck = deck_file(tmp)
            self.assertEqual(json.loads(deck.read_text())['profile_id'], legacy.NATIVE_PROFILE)
            runtime.read_deck(deck)
            with self.assertRaisesRegex(ValueError, 'unrecognized descriptor ROM/geometry'):
                legacy.read_deck(deck)

    def test_four_port_runtime_refuses_legacy_rom_shapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            deck = deck_file(tmp)
            good = json.loads(deck.read_text())
            fused = json.loads(json.dumps(good))
            fused['arena_bytes'][6] = 75202560
            moved = json.loads(json.dumps(good))
            ffn = next(op for op in moved['ops'] if op['words'][0] == 17)
            ffn['words'][5] = (7 << 28)            # the HP2 ROM's region-seven weight source
            stale = json.loads(json.dumps(good))
            stale['rom_sha256'] = PROFILE['refused_legacy']['rom_sha256'][0]
            for doc in (fused, moved, stale, {**good, 'profile_id': 0x01080000}, {**good, 'ops': good['ops'][:-1]}):
                deck.write_text(json.dumps(doc))
                with self.assertRaises(ValueError):
                    runtime.read_deck(deck)

    def test_kernel_interfaces_are_disjoint(self):
        def code(direction, size, number):
            return (direction << 30) | (size << 16) | (ord('G') << 8) | number
        old = {code(2, 96, 0x20), code(1, 24, 0x21), code(3, 40, 0x22), code(3, 48, 0x23), code(2, 16, 0x24)}
        first = LINUX['ioctl_first']
        new = {code(2, 160, first), code(1, 24, first+1), code(3, 40, first+2), code(3, 48, first+3), code(2, 16, first+4)}
        self.assertFalse(old & new)
        self.assertFalse({n & 0xff for n in old} & {n & 0xff for n in new})
        self.assertNotEqual(LINUX['device'], '/dev/kv260-gemma-decoder')
        self.assertNotEqual(LINUX['compatible'], PROFILE['refused_legacy']['compatible'])
        header = (HERE/'driver/gde1_ffn4.h').read_text()
        for number, name in enumerate(('INFO', 'LOAD', 'BEGIN', 'TOKEN', 'QUIET')):
            self.assertIn(f"'G',0x{first+number:02x},struct gd4_{name.lower()})", header)
        self.assertIn(f'#define GD4_ABI {LINUX["abi"]}U', header)
        self.assertIn(f'#define GD4_DEVICE "{LINUX["device"]}"', header)

    def test_legacy_runtime_refuses_four_port_device_report(self):
        fields = [1, 0x47444501, legacy.NATIVE_PROFILE, legacy.NATIVE_MASK, 0, 1, 2048, 1048576,
                  542, 545, 90112, 108527616, 4194304, legacy.NATIVE_MASK, 0xce, 0, *ARENA_BYTES, 0]
        with patch('os.open', return_value=21), patch('os.close'), \
                patch.object(legacy.PhysicalBackend, '_info', return_value=tuple(fields)), \
                patch.object(Path, 'read_text', side_effect=AssertionError('staged')), ExitStack() as handles:
            with self.assertRaisesRegex(ValueError, 'physical image'):
                legacy.PhysicalBackend(Path('unused'), handles)

    def test_legacy_arena_manifest_refused(self):
        doc = {'model_sha256': PROFILE['model_sha256'], 'arenas': legacy.CONTRACT['arenas']}
        with tempfile.TemporaryDirectory() as tmp, patch('os.open', return_value=21), patch('os.close'), \
                patch.object(PhysicalBackend, '_info', return_value=good_info()), \
                patch.object(PhysicalBackend, '_call', side_effect=AssertionError('issued an ioctl')), \
                ExitStack() as handles:
            path = Path(tmp)/'arenas.json'
            path.write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValueError, 'unrecognized arena manifest'):
                PhysicalBackend(path, handles)


class FailClosed(unittest.TestCase):
    """Physical mode has no CPU numeric path: every failure ends the request."""

    def run_main(self, tmp, backend_factory, vocabulary):
        deck = deck_file(tmp)
        trace = Path(tmp)/'trace.jsonl'
        argv = ['--backend', 'physical', '--model', str(deck), '--library', 'unused.so', '--trace', str(trace),
                '--prompt', 'x', '--max-tokens', '4', '--deck', str(deck), '--arenas', str(deck)]
        out = io.StringIO()
        with patch.object(runtime, 'digest', return_value=PROFILE['model_sha256']), \
                patch.object(runtime, 'PhysicalBackend', backend_factory), \
                patch.object(runtime, 'Vocabulary', vocabulary), redirect_stdout(out):
            try:
                runtime.main(argv)
                error = None
            except Exception as exc:
                error = exc
        return error, [json.loads(line) for line in trace.read_text().splitlines()], out.getvalue()

    def vocabulary(self):
        v = Mock()
        v.tokenize.return_value = [2, 9]
        v.piece.side_effect = lambda x: bytes([x & 255])
        v.lib.res_eog.return_value = 0
        return Mock(return_value=v), v

    def test_no_device_delivers_nothing(self):
        factory, v = self.vocabulary()
        with tempfile.TemporaryDirectory() as tmp:
            error, events, printed = self.run_main(tmp, PhysicalBackend, factory)
        self.assertIsInstance(error, OSError)
        self.assertIn(error.errno, (errno.ENOENT, errno.ENODEV, errno.EACCES))
        self.assertEqual([e['event'] for e in events], ['failed'])
        self.assertEqual(printed, '')
        factory.assert_not_called()

    def test_unreleased_device_delivers_nothing(self):
        factory, v = self.vocabulary()
        with tempfile.TemporaryDirectory() as tmp, patch('os.open', return_value=21), patch('os.close'), \
                patch.object(PhysicalBackend, '_info', return_value=good_info(w5=0, w23=0)):
            error, events, printed = self.run_main(tmp, PhysicalBackend, factory)
        self.assertRegex(str(error), 'physical image')
        self.assertEqual([e['event'] for e in events], ['failed'])
        self.assertEqual(printed, '')
        factory.assert_not_called()

    def test_midstream_fault_ends_request_without_cpu_math(self):
        factory, v = self.vocabulary()
        engine = Mock(loaded_bytes=289212928)
        engine.begin.return_value = {'issued': 1, 'retired': 1, 'cycles': 9, 'last_pc': 0}
        receipt = {'issued': 545, 'retired': 545, 'cycles': 9, 'last_pc': 545}
        engine.token.side_effect = [(None, receipt), (41, receipt), OSError(errno.EIO, 'poisoned')]
        with tempfile.TemporaryDirectory() as tmp:
            error, events, printed = self.run_main(tmp, Mock(return_value=engine), factory)
        self.assertIsInstance(error, OSError)
        self.assertEqual(factory.call_args.args[2], False)        # vocabulary only: no llama context
        v.winner.assert_not_called()
        self.assertEqual([e.get('event') or e['command'] for e in events],
                         ['initialized', 'BEGIN', 'TOKEN', 'TOKEN', 'failed'])
        self.assertFalse(events[0]['native_math'])
        self.assertEqual(printed, '')                             # no result object is published
        self.assertEqual(engine.token.call_count, 3)              # no retry, no substitute

    def test_bad_receipt_ends_request(self):
        factory, v = self.vocabulary()
        engine = Mock(loaded_bytes=289212928)
        engine.begin.return_value = {}
        engine.token.side_effect = [(7, {}), (None, {})]          # a warm-up step that returns a token
        with tempfile.TemporaryDirectory() as tmp:
            error, events, printed = self.run_main(tmp, Mock(return_value=engine), factory)
        self.assertRegex(str(error), 'gather state')
        self.assertEqual(events[-1]['event'], 'failed')
        v.winner.assert_not_called()
        v.piece.assert_not_called()


class Release(unittest.TestCase):
    def test_allowlist_is_empty_and_headers_are_current(self):
        self.assertEqual(generate.releases(), [])
        self.assertEqual((HERE/'driver/geometry.h').read_text(), generate.geometry_header())
        self.assertEqual((HERE/'cma_plan.h').read_text(), generate.cma_plan_header())
        header = (HERE/'driver/release.h').read_text()
        self.assertEqual(header, generate.release_header())
        self.assertIn('#define GD4_RELEASES 0', header)
        self.assertEqual(header.count('{ 0, NULL }'), 1)
        self.assertNotRegex(header, r'"[0-9a-f]{64}"')
        source = (HERE/'driver/gde1_ffn4.c').read_text()+(HERE/'driver/approval.inc').read_text()
        self.assertNotIn('module_param', source)
        self.assertEqual(source.count('d->approved = '), 1)

    def test_binding_needs_independent_evidence(self):
        entry = {'bitstream_sha256': 'a'*64, 'bitstream_bytes': 7797807, 'hardware_source_commit': HW['source_commit'],
                 'rom_sha256': ROM['sha256'], 'geometry_sha256': GEOMETRY, 'built_by': 'hardware owner',
                 'verified_by': 'coordinator', 'verification_evidence': 'path/to/receipt.json',
                 'verification_evidence_sha256': 'b'*64}
        doc = {'package': PROFILE['package'], 'package_version': PROFILE['package_version']}

        def load(releases):
            with patch.object(Path, 'read_text', return_value=json.dumps({**doc, 'releases': releases})):
                return generate.releases()
        with self.assertRaisesRegex(ValueError, 'reviewed archive|content addressed'):
            load([entry])
        bad = [{**entry, 'verified_by': 'hardware owner'}, {**entry, 'verified_by': ''},
               {**entry, 'rom_sha256': PROFILE['refused_legacy']['rom_sha256'][0]},
               {**entry, 'geometry_sha256': 'c'*64}, {**entry, 'hardware_source_commit': 'd2d2de6206ab0c80317859ce0086b3d8084c4f0b'},
               {**entry, 'bitstream_sha256': 'xyz'}, {**entry, 'bitstream_bytes': 0},
               {k: v for k, v in entry.items() if k != 'verification_evidence_sha256'}]
        for candidate in bad:
            with self.assertRaises(ValueError):
                load([candidate])
        with self.assertRaises(ValueError):
            load([entry, entry])


if __name__ == '__main__':
    unittest.main()
