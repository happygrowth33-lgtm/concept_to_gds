#!/usr/bin/env python3
"""Independent packed-Q8/Q40 arithmetic for the archived real prefill captures."""

import argparse
import hashlib
import json
import math
import struct
from pathlib import Path


MODEL_SHA = 'e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881'
WEIGHT_OFFSETS = {'gate': 187923648, 'up': 189318848}
CAPTURE_HASHES = {
    'short': (6, 'c12a89070bbcacf6588169fbe5ab3a5426828d8bf07df08609b3eaa085f83291',
              'ecd65e9df9c25f0f5311dca4797cca5bd1bae47008d205e58584f03af0c5a179'),
    'storage': (28, '0117f1d27d6d0b88914bfa26c904153acdd964c71216b9442d022f6a776219f2',
                '06704ab9e9aba2290e2dd606cd20d3fc2f4df8891605dc2d58da47738d0850db'),
}
WIDTH, ROWS, ROW_BYTES = 640, 2048, 680
CAPTURE_RECORD = struct.Struct('<64s5i')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sha_file(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def fp32(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def q40_f32_bits(raw):
    """Cast signed Q40 to binary32 with one round-to-nearest-ties-even."""
    if not -(1 << 63) <= raw < (1 << 63):
        raise ValueError('Q40 int64 overflow')
    magnitude = abs(raw)
    if not magnitude:
        return 0
    length = magnitude.bit_length()
    exponent = length - 1 - 40
    shift = length - 24
    if shift <= 0:
        significand = magnitude << -shift
    else:
        significand = magnitude >> shift
        discarded = magnitude - (significand << shift)
        halfway = 1 << (shift - 1)
        if discarded > halfway or (discarded == halfway and significand & 1):
            significand += 1
            if significand == 1 << 24:
                significand >>= 1
                exponent += 1
    return ((0x80000000 if raw < 0 else 0) | ((exponent + 127) << 23)
            | (significand & 0x7fffff))


def quantize(activation):
    out = bytearray()
    for start in range(0, WIDTH, 32):
        lane = activation[start:start + 32]
        if not all(map(math.isfinite, lane)):
            raise ValueError('Nonfinite F32 activation')
        d = fp32(max(map(abs, lane)) / 127)
        inverse = fp32(1 / d) if d else 0.0
        integers = [round(fp32(x * inverse)) for x in lane]
        out.extend(struct.pack('<e32b', d, *integers))
    return bytes(out)


def unpack(data):
    blocks = []
    for half, *lanes in struct.iter_unpack('<H32b', data):
        exponent = (half >> 10) & 31
        if exponent == 31:
            raise ValueError('Nonfinite binary16 scale in replay')
        mantissa = (half & 1023) + (1024 if exponent else 0)
        blocks.append((max(exponent, 1), -mantissa if half >> 15 else mantissa, lanes))
    return blocks


def scores(inputs, rows):
    for weights in rows:
        acc = 0
        for (ae, am, av), (we, wm, wv) in zip(inputs, weights, strict=True):
            dot = sum(a * w for a, w in zip(av, wv, strict=True))
            scaled = dot * am * wm
            shift = ae + we - 10
            term = scaled << shift if shift >= 0 else scaled >> -shift
            acc += term
            if not (-(1 << 63) <= term < (1 << 63) and -(1 << 63) <= acc < (1 << 63)):
                raise ValueError('Q40 range exceeded in archived capture')
        yield acc


def captured(path, tokens):
    roles = {f'blk.0.ffn_{role}.weight': role for role in WEIGHT_OFFSETS}
    found = {}
    with path.open('rb') as reader:
        while header := reader.read(CAPTURE_RECORD.size):
            name, graph, width, columns, rows, outputs = CAPTURE_RECORD.unpack(header)
            role = roles.get(name.split(b'\x00', 1)[0].decode())
            if graph != 0 or role is None:
                reader.seek(4 * (width * columns + rows * outputs), 1)
                continue
            if (width, columns, rows, outputs) != (WIDTH, tokens, ROWS, tokens) or role in found:
                raise ValueError('Unexpected step-zero capture tensor shape')
            act = reader.read(width * columns * 4)
            result = reader.read(rows * outputs * 4)
            found[role] = act, result
    if set(found) != set(WEIGHT_OFFSETS) or found['gate'][0] != found['up'][0]:
        raise ValueError('Expected byte-identical captured inputs to both projections')
    return found


def audit_prompt(data, ids, weights, prompt):
    tokens, capture_sha, ids_sha = CAPTURE_HASHES[prompt]
    if sha_file(data) != capture_sha or sha_file(ids) != ids_sha:
        raise ValueError('Wrong pinned capture bytes')
    ref = json.loads(ids.read_text())
    if len(ref['prompt_ids']) != tokens or len(ref['output_ids']) != 16 or ref['prompt_ids'][0] != 2:
        raise ValueError('Wrong pinned prefill or output scope')
    inputs = captured(data, tokens)
    activations = [quantize(row) for row in struct.iter_unpack('<640f', inputs['gate'][0])]
    encoded = [unpack(row) for row in activations]
    result = {'positions': tokens, 'capture_sha256': capture_sha, 'ids_sha256': ids_sha,
              'activation_q8_sha256': sha(b''.join(activations)), 'tensor_stats': {}}
    all_gold = {}
    for role, matrix in weights.items():
        old = inputs[role][1]
        received = list(struct.iter_unpack('<f', old))
        golden = [value for act in encoded for value in scores(act, matrix)]
        converted = b''.join(struct.pack('<I', q40_f32_bits(value)) for value in golden)
        made = list(struct.iter_unpack('<f', converted))
        errors = [abs(native - device) for (native,), (device,) in zip(received, made, strict=True)]
        if not all(map(math.isfinite, errors)):
            raise ValueError('Nonfinite native or Q40-derived F32 output')
        worst = max(range(len(errors)), key=errors.__getitem__)
        misses = sum(delta > 1e-5 + 1e-5 * abs(native)
                     for delta, (native,) in zip(errors, received, strict=True))
        result['tensor_stats'][role] = {
            'count': len(golden), 'native_f32_sha256': sha(old), 'converted_f32_sha256': sha(converted),
            'bit_equal': sum(old[i:i+4] == converted[i:i+4] for i in range(0, len(old), 4)),
            'outside_projection_tolerance': misses, 'max_abs_error': errors[worst],
            'rms_abs_error': math.sqrt(math.fsum(v*v for v in errors) / len(errors)),
            'worst_position': worst // ROWS, 'worst_output_row': worst % ROWS,
        }
        all_gold[role] = golden
    packed = bytearray()
    for position in range(tokens):
        for role in ('gate', 'up'):
            start = position * ROWS
            packed.extend(struct.pack('<2048q', *all_gold[role][start:start + ROWS]))
    result['position_major_q40_sha256'] = sha(packed)
    return result


def self_test():
    midpoint = (1 << 62) + (1 << 38)
    relaxed_double = struct.unpack('<I', struct.pack('<f', math.ldexp(float(midpoint + 1), -40)))[0]
    base = q40_f32_bits(1 << 62)
    if (q40_f32_bits(midpoint - 1) != base or q40_f32_bits(midpoint) != base
            or q40_f32_bits(midpoint + 1) != base + 1 or relaxed_double != base
            or q40_f32_bits(-midpoint - 1) != (0x80000000 | (base + 1))):
        raise ValueError('Single-rounding midpoint test failed')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('model', type=Path)
    parser.add_argument('captures', type=Path)
    args = parser.parse_args()
    self_test()
    if sha_file(args.model) != MODEL_SHA:
        raise ValueError('Wrong pinned model')
    weights, weight_sha = {}, {}
    with args.model.open('rb') as reader:
        for role, pos in WEIGHT_OFFSETS.items():
            reader.seek(pos)
            data = reader.read(ROWS * ROW_BYTES)
            weight_sha[role] = sha(data)
            weights[role] = [unpack(data[i:i + ROW_BYTES]) for i in range(0, len(data), ROW_BYTES)]
    report = {p: audit_prompt(args.captures / f'{p}.bin', args.captures / f'{p}.json', weights, p)
              for p in CAPTURE_HASHES}
    print(json.dumps({'model_sha256': MODEL_SHA, 'weights_sha256': weight_sha, 'results': report,
                      'scope': 'Actual pinned layer-zero CPU captures on prior ARM host, integer Q40 and single binary32 rounding offline'},
                     indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
