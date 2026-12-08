"""Finite single-session Gemma delivery for the four-port in-place FFN package (gde1-ffn4).

This runtime is bound to one ROM, one arena table and one kernel ABI through
profile.json. It shares the hardware ID, profile ID, operation mask and
retirement counts with the earlier HP2 fused-FFN package, so none of those is
accepted as identity. Physical mode has no CPU numeric path.
"""
import argparse
import collections
import ctypes as C
import hashlib
import json
import struct
import time
from contextlib import ExitStack
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROFILE = json.loads((HERE / 'profile.json').read_text())
HW, ROM, LINUX = PROFILE['hardware'], PROFILE['rom'], PROFILE['linux']
ARENAS = PROFILE['arenas']
ARENA_BYTES = [a['bytes'] for a in ARENAS]
IMMUTABLE_MASK = sum(1 << a['id'] for a in ARENAS if a['access'] == 'read_only')
CONTEXT, VOCAB = HW['context'], HW['vocab']
INFO_FORMAT = '<24I32s32s'


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def geometry_digest(profile=PROFILE):
    """Identity of everything the kernel and the device must agree on."""
    hw = profile['hardware']
    fixed = {
        'package': profile['package'], 'package_version': profile['package_version'],
        'abi': profile['linux']['abi'], 'model_sha256': profile['model_sha256'],
        'device_id': hw['device_id'], 'profile_id': hw['profile_id'], 'op_mask': hw['op_mask'],
        'context': hw['context'], 'warmup_retire': hw['warmup_retire'], 'gather_retire': hw['gather_retire'],
        'source_commit': hw['source_commit'], 'physical_source_commit': hw['physical_source_commit'],
        'stage_archive_sha256': hw['stage_archive_sha256'], 'rope_fix_commit': hw['rope_fix_commit'],
        'source_sha256': hw['source_sha256'], 'attention': hw['attention'],
        'local_transport': hw['local_transport'],
        'scheduled_mask': profile['rom']['scheduled_mask'], 'rom_sha256': profile['rom']['sha256'],
        'arenas': [[a['id'], a['name'], a['bytes'], a['access'], a.get('sha256')] for a in profile['arenas']],
    }
    return hashlib.sha256(json.dumps(fixed, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


GEOMETRY = geometry_digest()
require(len(ARENAS) == 7 and [a['id'] for a in ARENAS] == list(range(1, 8)) and
        ARENAS[6] == {'id': 7, 'name': 'reserved', 'bytes': 16, 'access': 'reserved'} and
        ROM['sha256'] not in PROFILE['refused_legacy']['rom_sha256'], 'profile is not the four-port package')


class Vocabulary:
    def __init__(self, library, model, native_math):
        lib = C.CDLL(str(library.resolve()))
        ptr, i, ip = C.c_void_p, C.c_int, C.POINTER(C.c_int32)
        signatures = {
            'open': (ptr, [C.c_char_p, i]),
            'tokenize': (i, [ptr, C.c_char_p, i, ip, i]),
            'piece': (i, [ptr, i, ptr, i]),
            'eog': (i, [ptr, i]),
            'reference_token': (i, [ptr, i, i, i, ip]),
            'close': (None, [ptr]),
        }
        for name, (ret, args) in signatures.items():
            fn = getattr(lib, 'res_' + name)
            fn.argtypes, fn.restype = args, ret
        self.lib = lib
        self.handle = lib.res_open(bytes(model), int(native_math))
        require(self.handle, 'vocabulary/model initialization failed')

    def close(self):
        self.lib.res_close(self.handle)

    def tokenize(self, text):
        raw = text.encode()
        dest = (C.c_int32 * CONTEXT)()
        n = self.lib.res_tokenize(self.handle, raw, len(raw), dest, CONTEXT)
        require(0 < n <= CONTEXT, 'prompt token count exceeds context')
        return list(dest[:n])

    def piece(self, token):
        dest = C.create_string_buffer(256)
        n = self.lib.res_piece(self.handle, token, dest, len(dest))
        if n < 0:
            dest = C.create_string_buffer(-n)
            n = self.lib.res_piece(self.handle, token, dest, len(dest))
        require(0 <= n <= len(dest), 'token detokenization failed')
        return dest.raw[:n]

    def winner(self, token, pos, gather):
        winner = C.c_int32(-1)
        rc = self.lib.res_reference_token(self.handle, token, pos, gather, C.byref(winner))
        require(rc == 0 and ((0 <= winner.value < VOCAB) if gather else winner.value == -1),
                f'native forward failed at {pos}, code {rc}')
        return winner.value if gather else None


def read_deck(path):
    """Admit exactly the pinned four-port ROM. The profile ID alone never admits a deck."""
    deck = json.loads(path.read_text())
    ops = deck['ops']
    binary = ''.join(''.join(f'{word:08x}' for word in reversed(op['words'])) + '\n' for op in ops).encode()
    actual = hashlib.sha256(binary).hexdigest()
    require(actual not in PROFILE['refused_legacy']['rom_sha256'] and
            deck['arena_bytes'][6] != PROFILE['refused_legacy']['arena7_bytes'],
            'this is the HP2 fused-FFN ROM; use the resident package, not gde1-ffn4')
    require(deck['profile_id'] == HW['profile_id'] and deck['model_sha256'] == PROFILE['model_sha256'] and
            deck['arena_bytes'] == ARENA_BYTES and deck['rope_positions'] == CONTEXT and
            len(ops) == ROM['entries'] == HW['gather_retire'] + 1 and
            [o['id'] for o in ops] == list(range(ROM['entries'])) and
            (deck['warmup_last_command'], deck['last_command']) == (HW['warmup_retire'], HW['gather_retire']) and
            actual == ROM['sha256'] == deck['rom_sha256'] and
            not any(word >> 28 == 7 for op in ops for word in op['words'][4:8]),
            'unrecognized descriptor ROM/geometry')
    return deck


class ReferenceBackend:
    def __init__(self, vocab, deck=None):
        self.vocab = vocab
        self.deck = deck
        self.next_pos = 0
        self.epoch = None

    def _audit(self, ops):
        if self.deck is None:
            return {}
        stages = [self.deck['ops'][k] for k in ops]
        return {'rom_first_pc': stages[0]['id'], 'rom_last_pc': stages[-1]['id'],
                'simulated_descriptors': len(stages),
                'simulated_opcode_counts': dict(collections.Counter(s['words'][0] for s in stages))}

    def begin(self, epoch):
        require(self.epoch is None and 0 < epoch <= 65535, 'bad reference epoch')
        self.epoch = epoch
        return {'cycles': None, **self._audit(range(1))}

    def token(self, epoch, token, pos, gather):
        require(epoch == self.epoch and pos == self.next_pos and 0 <= token < VOCAB,
                'bad reference token sequence')
        value = self.vocab.winner(token, pos, gather)
        self.next_pos += 1
        end = self.deck['last_command' if gather else 'warmup_last_command'] if self.deck is not None else 0
        return value, {'cycles': None, **self._audit(range(1, end+1))}


def check_info(info):
    """Reject anything but an approved, idle device bound to this exact package."""
    words, geometry, rom = info[:24], info[24], info[25]
    require(words[0:8] == (LINUX['abi'], HW['device_id'], HW['profile_id'], HW['op_mask'], HW['stub_mask'], 1,
                           CONTEXT, LINUX['load_max']) and
            words[8:15] == (HW['warmup_retire'], HW['gather_retire'], ARENA_BYTES[3], ARENA_BYTES[4], ARENA_BYTES[5],
                            HW['op_mask'], IMMUTABLE_MASK) and
            words[15] == 0 and list(words[16:23]) == ARENA_BYTES and words[23] == 1,
            'physical image, operation mask, profile or clean starting state rejected')
    require(geometry.hex() == GEOMETRY and rom.hex() == ROM['sha256'],
            'kernel driver is pinned to a different ROM or arena geometry')


class PhysicalBackend:
    def __init__(self, arena_manifest, stack):
        import fcntl
        import os
        self.ioctl = fcntl.ioctl
        self.fd = os.open(LINUX['device'], os.O_RDWR | os.O_CLOEXEC)
        stack.callback(os.close, self.fd)
        info = self._info()
        check_info(info)
        # The kernel owns approval: release table, trusted overlay digests and per-arena hashes.
        # Nothing here can set executable or approved.
        private = json.loads(arena_manifest.read_text())
        require(private.get('package') == PROFILE['package'] and private.get('geometry_sha256') == GEOMETRY and
                private['model_sha256'] == PROFILE['model_sha256'], 'unrecognized arena manifest')
        self.loaded_bytes = 0
        for fixed, src in zip(ARENAS, private['arenas'], strict=True):
            require(all(src.get(key) == val for key, val in fixed.items()), 'arena metadata mismatch')
            if fixed['access'] != 'read_only':
                require('source' not in src, 'only read-only arenas have a host source')
                continue
            path = arena_manifest.parent / src['source']
            h = hashlib.sha256()
            offset = 0
            with path.open('rb') as f:
                for chunk in iter(lambda: f.read(info[7]), b''):
                    require(offset + len(chunk) <= fixed['bytes'], 'arena overflow')
                    buf = C.create_string_buffer(chunk)
                    self._call(1, 1, struct.pack('<4IQ', fixed['id'], offset, len(chunk), 0, C.addressof(buf)))
                    h.update(chunk)
                    offset += len(chunk)
            require(offset == fixed['bytes'] and h.hexdigest() == fixed['sha256'], 'arena integrity mismatch')
            self.loaded_bytes += offset
        require(self._info()[15] == IMMUTABLE_MASK, 'hardware staging incomplete')
        self._quiet()

    def _call(self, direction, index, packed):
        data = bytearray(packed)
        code = (direction << 30) | (len(data) << 16) | (ord('G') << 8) | (LINUX['ioctl_first'] + index)
        self.ioctl(self.fd, code, data, True)
        return data

    def _info(self):
        return struct.unpack(INFO_FORMAT, self._call(2, 0, bytes(struct.calcsize(INFO_FORMAT))))

    def _quiet(self):
        status, fence, pending, quiescent = struct.unpack('<4I', self._call(2, 4, bytes(16)))
        require(not status & 1 and fence & 1 and pending == 0 and quiescent == 1, 'in-flight command')

    def _command(self, args, index, begin, gather):
        data = self._call(3, index, struct.pack('<' + 'I'*len(args), *args) + bytes(32))
        status, has_token, result, issued, retired, stale, cycles, pc = struct.unpack_from('<8I', data, 4*len(args))
        count = 1 if begin else HW['gather_retire'] if gather else HW['warmup_retire']
        require(status == (18 if begin else 10 if gather else 2) and has_token == int(gather)
                and issued == retired == count and not stale and cycles > 0 and (not gather or result < VOCAB),
                'command receipt failed')
        self._quiet()
        return (result if gather else None), {'issued': issued, 'retired': retired, 'cycles': cycles, 'last_pc': pc}

    def begin(self, epoch):
        return self._command([epoch, 0], 2, True, False)[1]

    def token(self, epoch, token, pos, gather):
        return self._command([epoch, token, pos, int(gather)], 3, False, gather)


def deliver(vocab, engine, prompt, limit, epoch, emit):
    ids = vocab.tokenize(prompt)
    require(1 <= epoch <= 65535 and limit > 0 and len(ids) + limit - 1 <= CONTEXT, 'epoch or budget exceeds geometry')
    emit({'command': 'BEGIN', 'epoch': epoch, **engine.begin(epoch)})
    outputs, raw, ttft, eog = [], bytearray(), None, False
    for pos in range(len(ids) + limit - 1):
        token = ids[pos] if pos < len(ids) else outputs[-1]
        gather = pos >= len(ids) - 1
        t0 = time.monotonic_ns()
        value, record = engine.token(epoch, token, pos, gather)
        require((value is not None) == gather, 'unexpected gather state')
        emit({'command': 'TOKEN', 'epoch': epoch, 'position': pos, 'input': token, 'gather': gather,
              'output': value, 'submit_wall_ns': time.monotonic_ns()-t0, **record})
        if gather:
            eog = bool(vocab.lib.res_eog(vocab.handle, value))
            if eog:
                break
            raw.extend(vocab.piece(value))
            outputs.append(value)
            if ttft is None:
                ttft = time.monotonic_ns()
    return ids, outputs, raw.hex(), ttft, eog


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend', choices=['native-reference', 'descriptor-model', 'physical'], required=True)
    for name in ('model', 'library', 'trace'):
        p.add_argument('--'+name, type=Path, required=True)
    p.add_argument('--prompt', required=True)
    p.add_argument('--max-tokens', type=int, default=16)
    p.add_argument('--epoch', type=int, default=1)
    p.add_argument('--deck', type=Path)
    p.add_argument('--arenas', type=Path)
    a = p.parse_args(argv)
    with ExitStack() as stack, a.trace.open('x', buffering=1) as f:
        def emit(record):
            f.write(json.dumps(record, separators=(',', ':'))+'\n')
        try:
            cold = time.monotonic_ns()
            require(digest(a.model) == PROFILE['model_sha256'], 'checkpoint digest mismatch')
            physical = a.backend == 'physical'
            if physical:
                require(a.arenas and a.deck, 'physical mode requires the four-port ROM and arena sources')
                profile = read_deck(a.deck)
                engine = PhysicalBackend(a.arenas, stack)
            # Physical mode opens the vocabulary only: no context, so no CPU forward pass exists to fall back to.
            vocab = Vocabulary(a.library, a.model, not physical)
            stack.callback(vocab.close)
            if not physical:
                if a.backend == 'descriptor-model':
                    require(a.deck, 'descriptor model needs its frozen ROM')
                profile = read_deck(a.deck) if a.backend == 'descriptor-model' else None
                engine = ReferenceBackend(vocab, profile)
            start = time.monotonic_ns()
            emit({'event': 'initialized', 'backend': a.backend, 'native_math': not physical,
                  'package': PROFILE['package'], 'geometry_sha256': GEOMETRY, 'checkpoint': PROFILE['model_sha256'],
                  'profile_id': profile['profile_id'] if profile else None,
                  'rom_sha256': profile['rom_sha256'] if profile else None,
                  'cold_start_ns': start-cold, 'immutable_stage_bytes': getattr(engine, 'loaded_bytes', None)})
            ids, out, raw, first, eog = deliver(vocab, engine, a.prompt, a.max_tokens, a.epoch, emit)
            end = time.monotonic_ns()
            result = {'backend': a.backend, 'physical': physical, 'package': PROFILE['package'],
                      'prompt_ids': ids, 'output_ids': out, 'delivered_hex': raw, 'eog': eog,
                      'cold_start_ns': start-cold, 'service_elapsed_ns': end-cold, 'request_elapsed_ns': end-start,
                      'ttft_ns': first-start if first else None,
                      'incremental_tok_s': (len(out)-1)*1e9/(end-first) if len(out) > 1 else None,
                      'delivered_tok_s': len(out)*1e9/(end-start), 'cold_inclusive_tok_s': len(out)*1e9/(end-cold)}
            emit({'event': 'complete', **result})
            print(json.dumps(result))
        except Exception as exc:
            emit({'event': 'failed', 'backend': a.backend, 'package': PROFILE['package'], 'error': str(exc)})
            raise


if __name__ == '__main__':
    main()
