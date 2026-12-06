#!/usr/bin/env python3
"""Reconstruct the RTL descriptor trace from just the frozen input geometry."""

import json
import sys
from pathlib import Path


WINDOW = 512
ROW_BYTES = 512
PAGE_BYTES = 4096
BEAT_BYTES = 16
WORD_MASK = (1 << 32) - 1
HASH_OFFSET = 0x811C9DC5
HASH_MULTIPLIER = 0x01000193


def descriptor_stats(request):
    length, tile = request['seq_len'], request['tile_tokens']
    visible = min(length, WINDOW) if request['local_mode'] else length
    tiles = (visible + tile - 1) // tile
    ring = request['ring_en']
    page_splits = ring_splits = bursts = 0
    transferred = [0, 0]
    digest = HASH_OFFSET

    for tile_id, offset in enumerate(range(0, visible, tile)):
        size = min(visible - offset, tile)
        slot = (request['ring_head_tok'] + offset) % WINDOW if ring else length - visible + offset
        for phase, base in enumerate((request['k_base_addr'], request['v_base_addr'])):
            spans = [(base + ROW_BYTES * slot, ROW_BYTES * size)]
            if ring and slot + size > WINDOW:
                before_wrap = WINDOW - slot
                spans = [(base + ROW_BYTES * slot, ROW_BYTES * before_wrap),
                         (base, ROW_BYTES * (size - before_wrap))]
                ring_splits += 1
            descriptors = []
            for address, size_bytes in spans:
                end = address + size_bytes
                if end > 1 << 32:
                    raise ValueError(f'Unrepresentable configured 32-bit span {address:#x}..{end:#x}')
                while address < end:
                    boundary = (address // PAGE_BYTES + 1) * PAGE_BYTES
                    next_address = min(boundary, end)
                    burst_bytes = next_address - address
                    if (address | burst_bytes) % BEAT_BYTES:
                        raise ValueError('Unaligned scheduled burst')
                    page_splits += next_address < end
                    descriptors.append((address, burst_bytes // BEAT_BYTES))
                    address = next_address
            for i, (address, beats) in enumerate(descriptors):
                last = i == len(descriptors) - 1
                terminal = last and phase == 1 and tile_id == tiles - 1
                packed = (terminal << 31) | (last << 30) | (phase << 29) | (tile_id << 17) | (size << 9) | beats
                digest = ((digest ^ address) * HASH_MULTIPLIER) & WORD_MASK
                digest = ((digest ^ packed) * HASH_MULTIPLIER) & WORD_MASK
                bursts += 1
                transferred[phase] += beats * BEAT_BYTES

    return {'tiles_issued': tiles, 'valid_kv_tokens': visible, 'dma_cmd_count': bursts,
            'k_bytes_read': transferred[0], 'v_bytes_read': transferred[1],
            'total_beats': sum(transferred) // BEAT_BYTES, 'ring_wrap_splits': ring_splits,
            'split_4k_count': page_splits, 'sched_digest': f'0x{digest:08x}'}


def verify(trace):
    checked = 0
    with trace.open() as source:
        for line in source:
            request = json.loads(line)
            if 'sched_digest' not in request or 'seq_len' not in request:
                continue
            if request.get('err_cfg'):
                continue
            expected = descriptor_stats(request)
            actual = {key: request[key] for key in expected}
            if actual != expected:
                raise ValueError(f'Descriptor evidence mismatch on line {checked + 1}: {actual} vs {expected}')
            checked += 1
    if not checked:
        raise ValueError('No complete descriptor cases in trace')
    print(f'{checked} descriptor cases matched independent bytes, beats, page/ring splits and digest')


if __name__ == '__main__':
    verify(Path(sys.argv[1]))
