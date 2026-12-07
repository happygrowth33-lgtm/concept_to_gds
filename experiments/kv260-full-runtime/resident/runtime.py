"""Finite single-session Gemma prompt delivery with explicit per-command evidence."""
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
CONTRACT = json.loads((HERE / 'arena-contract.json').read_text())
ROM_HASH = 'a7bb6e424bcb7de9326faf38167a1b84664a66a9310c79f08b95c5b900f0fe78'
PROFILE = 0x01080000
CONTEXT = 2048
VOCAB = 262144


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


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
    deck = json.loads(path.read_text())
    ops = deck['ops']
    binary = ''.join(''.join(f'{word:08x}' for word in reversed(op['words'])) + '\n' for op in ops).encode()
    require(deck['model_sha256'] == CONTRACT['model_sha256'] and
            deck['arena_bytes'] == [a['bytes'] for a in CONTRACT['arenas']] and
            deck['profile_id'] == PROFILE and deck['rope_positions'] == CONTEXT and
            len(ops) == 637 and [o['id'] for o in ops] == list(range(637)) and
            (deck['warmup_last_command'], deck['last_command']) == (632, 636) and
            hashlib.sha256(binary).hexdigest() == ROM_HASH == deck['rom_sha256'],
            'unrecognized descriptor ROM/geometry')
    return ops


class ReferenceBackend:
    def __init__(self, vocab, deck=None):
        self.vocab = vocab
        self.deck = deck
        self.next_pos = 0
        self.epoch = None

    def _audit(self, ops):
        if self.deck is None:
            return {}
        stages = [self.deck[k] for k in ops]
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
        return value, {'cycles': None, **self._audit(range(1, 637 if gather else 633))}


class PhysicalBackend:
    def __init__(self, arena_manifest, stack):
        import fcntl
        import os
        self.ioctl = fcntl.ioctl
        self.fd = os.open('/dev/kv260-gemma-decoder', os.O_RDWR | os.O_CLOEXEC)
        stack.callback(os.close, self.fd)
        info = self._info()
        require(info[0:8] == (1, 0x47444501, PROFILE, 0xfffe, 0, 1, CONTEXT, 1048576) and
                info[8:15] == (632, 636, 90112, 108527616, 4194304, 0xfffe, 0xce) and
                info[15] == 0 and list(info[16:23]) == [x['bytes'] for x in CONTRACT['arenas']],
                'physical image, operation mask, profile or clean starting state rejected')
        # The trusted kernel validates the exact approved DT image digest and per-arena hashes.
        # An incomplete image never sets executable. Software cannot claim a trusted digest.
        private = json.loads(arena_manifest.read_text())
        require(private['model_sha256'] == CONTRACT['model_sha256'], 'unrecognized arena manifest')
        self.loaded_bytes = 0
        for fixed, src in zip(CONTRACT['arenas'], private['arenas'], strict=True):
            require(all(src.get(key) == val for key, val in fixed.items()), 'arena metadata mismatch')
            if fixed['access'] == 'device_state':
                continue
            path = Path(src['source'])
            h = hashlib.sha256()
            offset = 0
            with path.open('rb') as f:
                for chunk in iter(lambda: f.read(info[7]), b''):
                    require(offset + len(chunk) <= fixed['bytes'], 'arena overflow')
                    buf = C.create_string_buffer(chunk)
                    self._call(1, 0x21, struct.pack('<4IQ', fixed['id'], offset, len(chunk), 0, C.addressof(buf)))
                    h.update(chunk)
                    offset += len(chunk)
            require(offset == fixed['bytes'] and h.hexdigest() == fixed['sha256'], 'arena integrity mismatch')
            self.loaded_bytes += offset
        require(self._info()[15] == 0xce, 'hardware staging incomplete')
        self._quiet()

    def _call(self, direction, ident, packed):
        data = bytearray(packed)
        code = (direction << 30) | (len(data) << 16) | (ord('G') << 8) | ident
        self.ioctl(self.fd, code, data, True)
        return data

    def _info(self):
        return struct.unpack('<24I', self._call(2, 0x20, bytes(96)))

    def _quiet(self):
        status, fence, pending, quiescent = struct.unpack('<4I', self._call(2, 0x24, bytes(16)))
        require(not status & 1 and fence & 1 and pending == 0 and quiescent == 1, 'in-flight command')

    def _command(self, args, ident, begin, gather):
        data = self._call(3, ident, struct.pack('<' + 'I'*len(args), *args) + bytes(32))
        status, has_token, result, issued, retired, stale, cycles, pc = struct.unpack_from('<8I', data, 4*len(args))
        count = 1 if begin else 636 if gather else 632
        require(status == (18 if begin else 10 if gather else 2) and has_token == int(gather)
                and issued == retired == count and not stale and cycles > 0 and (not gather or result < VOCAB),
                'command receipt failed')
        self._quiet()
        return (result if gather else None), {'issued': issued, 'retired': retired, 'cycles': cycles, 'last_pc': pc}

    def begin(self, epoch):
        return self._command([epoch, 0], 0x22, True, False)[1]

    def token(self, epoch, token, pos, gather):
        return self._command([epoch, token, pos, int(gather)], 0x23, False, gather)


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


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend', choices=['native-reference', 'descriptor-model', 'physical'], required=True)
    for name in ('model', 'library', 'trace'):
        p.add_argument('--'+name, type=Path, required=True)
    p.add_argument('--prompt', required=True)
    p.add_argument('--max-tokens', type=int, default=16)
    p.add_argument('--epoch', type=int, default=1)
    p.add_argument('--deck', type=Path)
    p.add_argument('--arenas', type=Path)
    a = p.parse_args()
    with ExitStack() as stack, a.trace.open('x', buffering=1) as f:
        def emit(record):
            f.write(json.dumps(record, separators=(',', ':'))+'\n')
        try:
            cold = time.monotonic_ns()
            require(digest(a.model) == CONTRACT['model_sha256'], 'checkpoint digest mismatch')
            physical = a.backend == 'physical'
            if physical:
                require(a.arenas, 'physical mode requires arena sources')
                engine = PhysicalBackend(a.arenas, stack)
            vocab = Vocabulary(a.library, a.model, not physical)
            stack.callback(vocab.close)
            if not physical:
                if a.backend == 'descriptor-model':
                    require(a.deck, 'descriptor model needs its frozen ROM')
                ops = read_deck(a.deck) if a.backend == 'descriptor-model' else None
                engine = ReferenceBackend(vocab, ops)
            start = time.monotonic_ns()
            emit({'event':'initialized','backend':a.backend,'native_math':not physical,'checkpoint':CONTRACT['model_sha256'],
                  'cold_start_ns':start-cold,'immutable_stage_bytes':getattr(engine,'loaded_bytes',None)})
            ids, out, raw, first, eog = deliver(vocab, engine, a.prompt, a.max_tokens, a.epoch, emit)
            end = time.monotonic_ns()
            result = {'backend':a.backend,'physical':physical,'prompt_ids':ids,'output_ids':out,'delivered_hex':raw,'eog':eog,
                      'cold_start_ns':start-cold,'service_elapsed_ns':end-cold,'request_elapsed_ns':end-start,
                      'ttft_ns':first-start if first else None,'incremental_tok_s':(len(out)-1)*1e9/(end-first) if len(out)>1 else None,
                      'delivered_tok_s':len(out)*1e9/(end-start),'cold_inclusive_tok_s':len(out)*1e9/(end-cold)}
            emit({'event':'complete',**result});print(json.dumps(result))
        except Exception as exc:
            emit({'event':'failed','backend':a.backend,'error':str(exc)})
            raise


if __name__ == '__main__':
    main()
