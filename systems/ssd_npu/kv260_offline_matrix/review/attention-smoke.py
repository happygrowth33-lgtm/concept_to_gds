#!/usr/bin/env python3
"""Check the provider streaming library against explicit sparse FP64 attention."""

import ctypes
import math
import struct
import sys
from pathlib import Path


WIDTH = 256
QUERIES = ((1.0, 0.0), (-1.0, 0.0), (0.5, 1.0), (0.0, 0.0))
OUTPUT_DIMS = (0, WIDTH - 1)
OUTPUT_LENGTH = len(QUERIES) * WIDTH
WINDOW = 512
RING_HEAD = 503


class Stats(ctypes.Structure):
    _fields_ = [
        ('positions', ctypes.c_uint32), ('tiles', ctypes.c_uint32), ('tail', ctypes.c_uint32),
        ('key_bytes', ctypes.c_uint64), ('value_bytes', ctypes.c_uint64),
        ('rescales', ctypes.c_uint32), ('nonfinite', ctypes.c_uint32),
    ]


def half_bits(value):
    return int.from_bytes(struct.pack('<e', value), 'little')


def dense_oracle(keys, values):
    result = []
    for qa, qb in QUERIES:
        scores = [(ka * qa + kb * qb) / 16 for ka, kb in keys]
        maximum = max(scores)
        weights = [math.exp(score - maximum) for score in scores]
        total = math.fsum(weights)
        for component in range(len(OUTPUT_DIMS)):
            result.append(math.fsum(w * value[component] for w, value in zip(weights, values)) / total)
    return result


def verify(library):
    call = ctypes.CDLL(str(library)).streaming_attention_online_fp32
    call.argtypes = ([ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_uint16),
                      ctypes.POINTER(ctypes.c_uint16)] + [ctypes.c_uint32] * 5
                     + [ctypes.POINTER(ctypes.c_float), ctypes.POINTER(Stats)])
    call.restype = ctypes.c_int
    queries = (ctypes.c_float * OUTPUT_LENGTH)()
    for head, (a, b) in enumerate(QUERIES):
        queries[head * WIDTH] = a
        queries[head * WIDTH + 1] = b

    worst = 0.0
    cases = 0
    for length in (32, 512, 2048, 8192, 33, 513):
        keys = [((-1600, 0, 1600)[3 * i // length], i % 9 - 4) for i in range(length)]
        values = [(i % 5 - 2, (i * 7) % 17 - 8) for i in range(length)]
        for local, ring in ((0, 0), (1, 0), (1, 1)):
            start = max(0, length - WINDOW) if local else 0
            visible = length - start
            capacity = WINDOW if ring else length
            key_buffer = (ctypes.c_uint16 * (capacity * WIDTH))()
            value_buffer = (ctypes.c_uint16 * (capacity * WIDTH))()
            for i in range(start, length):
                slot = (RING_HEAD + i - start) % WINDOW if ring else i
                offset = slot * WIDTH
                key_buffer[offset], key_buffer[offset + 1] = map(half_bits, keys[i])
                for d, value in zip(OUTPUT_DIMS, values[i]):
                    value_buffer[offset + d] = half_bits(value)
            expected = dense_oracle(keys[start:], values[start:])

            for tile in (32, 64, 128):
                output = (ctypes.c_float * OUTPUT_LENGTH)()
                stats = Stats()
                configuration = (length, tile, local, ring)
                code = call(queries, key_buffer, value_buffer, *configuration, RING_HEAD, output, ctypes.byref(stats))
                if code != 0 or stats.nonfinite:
                    raise ValueError(f'Streaming kernel failed {configuration}: {code}')
                totals = (stats.positions, stats.tiles, stats.key_bytes, stats.value_bytes)
                if totals != (visible, (visible + tile - 1) // tile, visible * 512, visible * 512):
                    raise ValueError(f'Coverage or tile counters mismatch {configuration}: {totals}')
                if any(output[h * WIDTH + d] != 0 for h in range(len(QUERIES)) for d in range(1, WIDTH - 1)):
                    raise ValueError(f'Streaming kernel produced a value for a zero dimension {configuration}')
                actual = [output[h * WIDTH + d] for h in range(len(QUERIES)) for d in OUTPUT_DIMS]
                if not all(map(math.isfinite, actual)):
                    raise ValueError(f'Nonfinite output {configuration}')
                error = max(abs(a - b) for a, b in zip(actual, expected))
                if error >= 5e-6:
                    raise ValueError(f'Dense FP64 mismatch {configuration}: {error}')
                worst = max(worst, error)
                cases += 1
    print(f'{cases} independent software attention checks, maximum absolute error {worst:.9g}')


if __name__ == '__main__':
    verify(Path(sys.argv[1]).resolve(strict=True))
