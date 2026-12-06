#!/usr/bin/env python3
"""Read-only independent calibration and Gemma attention work accounting."""

import csv
import hashlib
import json
import math
from fractions import Fraction
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
IMAGES = {
    '200': ('khh1-img-01', Fraction(2), '6c9417f6bb14daf802094224c0639258d45ea6943815efd4a637799be72c2e94'),
    '213': ('khh1-img-02-213m', Fraction(32, 15), 'fa270649d544626eed8df360c90759aba8f40e0bb8af0dc23b93cd2b6c788aa6'),
}
LAYERS_LOCAL, LAYERS_GLOBAL, WINDOW = 15, 3, 512
Q_HEADS, KV_HEADS, KEY_DIM, VALUE_DIM, KV_ELEMENT_BYTES = 4, 1, 256, 256, 2
LENGTHS, TILES = (32, 512, 2048, 8192), (32, 64, 128)
PAYLOAD_BANDWIDTH = (6.75, 10.0, 12.8)
LM_WEIGHTS_BYTES = 262144 * 640 // 32 * 34
HEAD_BYTES_2PORT = LM_WEIGHTS_BYTES + 2 * 688
HEAD_BYTES_4PORT = LM_WEIGHTS_BYTES + 4 * 688


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_trace(image, divider, bit_sha):
    phys = ROOT / image / 'physical'
    start, end = (read(phys / f'quiescence-{key}.json') for key in ('start', 'end'))
    if any(x['quiescent'] != 1 or x['pending'] != 0 for x in (start, end)):
        raise ValueError(f'{image} missing idle evidence')
    if start['pl0_ref_hz'] != end['pl0_ref_hz'] or start['pl0_ref_hz'] <= 0:
        raise ValueError(f'{image} inconsistent PL clock')
    fabric_hz = float(start['pl0_ref_hz'] * divider)
    trial = phys / 'model'
    manifest = read(trial / 'manifest.json')
    if manifest['kind'] != 'KHH1' or manifest['bitstream_sha256'] != bit_sha:
        raise ValueError(f'{image} image identity mismatch')
    if any(manifest[key]['cpu_khz'] != 1333333 or manifest[key]['governor'] != 'userspace'
           for key in ('before', 'after')):
        raise ValueError(f'{image} CPU clock mismatch')
    path = trial / 'runs.jsonl'
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    pl = {(r['prompt'], r['round']): r for r in rows if r['arm'] == 'pl' and r['round']}
    if len(rows) != 21 or set(pl) != {(p, r) for p in ('short', 'storage') for r in (1, 2, 3)}:
        raise ValueError(f'{image} incomplete paired trial')
    totals = dict.fromkeys(('calls', 'cycles', 'ioctl_ns', 'driver_ns', 'bytes'), 0)
    total_application_s = 0.0
    for request in pl.values():
        if len(request['output_ids']) != 16 or not 0 < request['ttft_s'] < request['elapsed_s']:
            raise ValueError(f'{image} invalid application window')
        total_application_s += request['elapsed_s']
        for phase, count in (('prefill', 1), ('decode', 15)):
            dma = request['dma'][phase]
            hook = request['hook'][phase]
            if (dma['calls'] != count or dma['bytes'] != HEAD_BYTES_2PORT * count
                    or dma['rows'] != 262144 * count or hook['certified'] != count
                    or hook['errors'] or hook['fallback'] or dma['flagged_calls']
                    or dma['cycles'] < count * (HEAD_BYTES_2PORT // 32)
                    or not dma['ioctl_ns'] >= dma['driver_ns'] >= dma['cycles'] * 1e9 / fabric_hz):
                raise ValueError(f'{image} invalid {phase} transfer evidence')
            for key in totals:
                totals[key] += dma[key]
    n = totals['calls']
    fabric_seconds = totals['cycles'] / fabric_hz
    ioctl_seconds = totals['ioctl_ns'] / 1e9
    throughput = totals['bytes'] / fabric_seconds
    return {
        'trace_sha256': sha(path), 'trace_relative': str(path.relative_to(ROOT)), 'timed_search_calls': n,
        'fabric_hz_derived': fabric_hz, 'ports': 2, 'bytes_each': HEAD_BYTES_2PORT,
        'weighted_bytes_per_cycle': totals['bytes'] / totals['cycles'],
        'port_ceiling_fraction': throughput / (2 * 16 * fabric_hz),
        'weighted_fabric_GB_s': throughput / 1e9,
        'mean_fabric_ms': fabric_seconds * 1000 / n, 'mean_ioctl_ms': ioctl_seconds * 1000 / n,
        'mean_non_fabric_ioctl_ms': (ioctl_seconds - fabric_seconds) * 1000 / n,
        'mean_non_ioctl_application_ms_per_output': (total_application_s - ioctl_seconds) * 1000 / n,
        'mean_application_ms_per_output': total_application_s * 1000 / n,
        'total_timed_search': totals,
    }


def predict_clocks(observed):
    checks = []
    for train, holdout in (('200', '213'), ('213', '200')):
        a, b = observed[train], observed[holdout]
        scale = a['fabric_hz_derived'] / b['fabric_hz_derived']
        fabric = a['mean_fabric_ms'] * scale
        ioctl = fabric + a['mean_non_fabric_ioctl_ms']
        app = ioctl + a['mean_non_ioctl_application_ms_per_output']
        checks.append({
            'fit_clock_only': train, 'held_out_clock': holdout,
            'predicted_fabric_ms': fabric, 'actual_fabric_ms': b['mean_fabric_ms'],
            'fabric_predicted_minus_actual_ms': fabric - b['mean_fabric_ms'],
            'fabric_relative_error_pct': 100 * (fabric / b['mean_fabric_ms'] - 1),
            'predicted_ioctl_ms': ioctl, 'actual_ioctl_ms': b['mean_ioctl_ms'],
            'ioctl_predicted_minus_actual_ms': ioctl - b['mean_ioctl_ms'],
            'predicted_pooled_application_tok_s': 1000 / app,
            'actual_pooled_application_tok_s': 1000 / b['mean_application_ms_per_output'],
        })
    return checks


def row(length, tile):
    local = min(length, WINDOW)
    live = LAYERS_LOCAL * local + LAYERS_GLOBAL * length
    local_tiles = (local + tile - 1) // tile
    global_tiles = (length + tile - 1) // tile
    tiles = LAYERS_LOCAL * local_tiles + LAYERS_GLOBAL * global_tiles
    full_tile_positions = tiles * tile
    payload_per_position = KV_HEADS * (KEY_DIM + VALUE_DIM) * KV_ELEMENT_BYTES
    qk_pv_macs_per_position = Q_HEADS * (KEY_DIM + VALUE_DIM)
    # Grouped heads share one K/V load. Materialized padded tiles are a sensitivity.
    payload = live * payload_per_position
    read_padding = full_tile_positions * payload_per_position
    return {
        'decode_length_including_newest': length, 'tile_positions': tile,
        'local_tokens_per_layer': local, 'global_tokens_per_layer': length,
        'live_layer_positions': live, 'tiles_all_layers': tiles,
        'logical_KV_read_bytes': payload, 'full_tile_KV_read_bytes': read_padding,
        'query_key_macs': live * Q_HEADS * KEY_DIM,
        'probability_value_macs': live * Q_HEADS * VALUE_DIM,
        'QK_plus_PV_macs': live * qk_pv_macs_per_position,
        'QK_plus_PV_flops_2_per_mac': live * qk_pv_macs_per_position * 2,
        'logical_normalized_probabilities': live * Q_HEADS,
        'ideal_read_ms_by_decimal_GB_s': {str(b): payload / (b * 1e6) for b in PAYLOAD_BANDWIDTH},
        'ideal_padded_read_ms_by_decimal_GB_s': {str(b): read_padding / (b * 1e6) for b in PAYLOAD_BANDWIDTH},
        'cpu_attention_only_break_even_min_ms': {str(b): payload / (b * 1e6) for b in PAYLOAD_BANDWIDTH},
    }


def crosscheck_analytic_sibling(rows):
    sibling = ROOT / 'offline-matrix' / 'analytic'
    attn_path, kernels_path = sibling / 'attention.csv', sibling / 'kernels.csv'
    if not attn_path.is_file() or not kernels_path.is_file():
        return {'analytic_sibling': 'not available'}
    by_shape = {(r['decode_length_including_newest'], r['tile_positions']): r for r in rows}
    clocks_rates = {('2', '213.33', '6.75'), ('4', '200', '10'), ('4', '200', '12.637'), ('4', '200', '12.8')}
    lane_rates = {'16', '32', '64', '128', '1248'}

    def metrics(candidate):
        cfg = tuple(candidate[k] for k in ('ports', 'clock_mhz', 'rate_label'))
        lanes = candidate['mac_per_cycle']
        if cfg not in clocks_rates or lanes not in lane_rates:
            raise ValueError(f'Unexpected provider rate or clock: {cfg}, {lanes}')
        bandwidth = float(candidate['rate_gb_per_s']) * 1e9
        clock_hz = float(cfg[1]) * 1e6
        mem_ms = float(candidate['bytes']) / bandwidth * 1e3
        mac_ms = float(candidate['mac']) / (int(lanes) * clock_hz) * 1e3
        expected = {'stream_floor_ms': mem_ms, 'compute_floor_ms': mac_ms,
                    'pl_floor_ms': max(mem_ms, mac_ms), 'cpu_stage_must_exceed_ms': max(mem_ms, mac_ms),
                    'mac_per_cycle_to_match_stream': float(candidate['mac']) / float(candidate['bytes'])
                    * bandwidth / clock_hz}
        for k, value in expected.items():
            if not math.isclose(float(candidate[k]), value, rel_tol=1e-5):
                raise ValueError(f'Provider {k} {candidate[k]} disagrees with {value}: {cfg}, {lanes}')
        if candidate['binding'] != ('bytes' if mem_ms >= mac_ms else 'mac'):
            raise ValueError(f'Provider bottleneck mismatch: {cfg}, {lanes}')
        return (*cfg, lanes)

    keys = set()
    with attn_path.open(newline='') as source:
        for candidate in csv.DictReader(source):
            shape = tuple(int(candidate[k]) for k in ('context', 'tile_positions'))
            kv_head, storage = candidate['kv_head'], candidate['kv_storage']
            key = (*shape, kv_head, storage, *metrics(candidate))
            if (key in keys or kv_head not in ('shared', 'per query head') or storage not in ('cold', 'persistent')):
                raise ValueError(f'Invalid provider configuration {key}')
            keys.add(key)
            reference = by_shape[shape]
            repeats = 1 if kv_head == 'shared' else Q_HEADS
            one_tile_bytes = shape[1] * KV_HEADS * (KEY_DIM + VALUE_DIM) * KV_ELEMENT_BYTES
            kv_write_bytes = 18 * KV_HEADS * (KEY_DIM + VALUE_DIM) * KV_ELEMENT_BYTES
            expected = {
                'bytes': reference['full_tile_KV_read_bytes'] * repeats if storage == 'cold' else kv_write_bytes,
                'logical_bytes': reference['logical_KV_read_bytes'] * repeats if storage == 'cold' else kv_write_bytes,
                'live_layer_positions': reference['live_layer_positions'],
                'mac': reference['QK_plus_PV_macs'], 'tiles': reference['tiles_all_layers'],
                'tile_buffer_bytes': one_tile_bytes, 'resident_kv_bytes': reference['logical_KV_read_bytes'],
            }
            actual = {k: int(candidate[k]) for k in expected}
            if actual != expected:
                raise ValueError(f'Attention formula mismatch {key}: {actual} vs {expected}')
    if len(keys) != len(by_shape) * 4 * len(clocks_rates) * len(lane_rates):
        raise ValueError(f'Attention sibling returned {len(keys)} distinct points')

    weights = {
        'head_2port_khh1': (262144 * 640, 2 * 688, 1, 1), 'head_4port_khh2': (262144 * 640, 4 * 688, 1, 1),
        'ffn_gate_up': (18 * 2 * 640 * 2048, 0, 36, 18), 'ffn_down': (18 * 2048 * 640, 0, 18, 18),
        'attn_qkv': (18 * 640 * (4 * 256 + 256 + 256), 0, 54, 18), 'attn_out': (18 * 4 * 256 * 640, 0, 18, 18),
    }
    kernel_keys = set()
    with kernels_path.open(newline='') as source:
        for candidate in csv.DictReader(source):
            name = candidate['kernel']
            key = (name, *metrics(candidate))
            if key in kernel_keys or (name == 'head_2port_khh1' and candidate['ports'] != '2'):
                raise ValueError(f'Invalid kernel configuration {key}')
            kernel_keys.add(key)
            mac, header, unfused, fused = weights[name]
            if tuple(int(candidate[k]) for k in ('mac', 'bytes', 'commands_per_op', 'commands_fused')) != (
                    mac, mac // 32 * 34 + header, unfused, fused):
                raise ValueError(f'Q8_0 weight shape mismatch for {name}')
    if len(kernel_keys) != (1 + (len(weights) - 1) * len(clocks_rates)) * len(lane_rates):
        raise ValueError(f'Kernel sibling returned {len(kernel_keys)} distinct points')
    return {
        'attention_csv_sha256': sha(attn_path), 'attention_structural_rows_equal': len(keys),
        'kernels_csv_sha256': sha(kernels_path), 'kernel_shape_rows_equal': len(kernel_keys),
        'scope': 'Integer work and declared roofline formula equality. No measured timing, hardware feasibility, or numeric contract claimed.',
    }


def report():
    observed = {f: parse_trace(*args) for f, args in IMAGES.items()}
    attention_rows = [row(length, tile) for length in LENGTHS for tile in TILES]
    return {
        'calibration_scope': 'Physical KHH1 full output-head, two ports, pooled search prefill+decode, warmup/holdout excluded.',
        'observed': observed,
        'leave_one_clock_out_validation': predict_clocks(observed),
        'unmeasured_head_four_port': {
            'full_head_unique_weights_bytes': LM_WEIGHTS_BYTES,
            'stream_bytes': HEAD_BYTES_4PORT,
            'nominal_port_ceiling_GB_s': 4 * 16 * 200e6 / 1e9,
            'ideal_read_ms_by_decimal_GB_s': {str(b): HEAD_BYTES_4PORT / (b * 1e6) for b in PAYLOAD_BANDWIDTH},
            'scope': 'Bandwidth sensitivity only. Four-port DDR efficiency and measured E2E are unknown.'},
        'attention_model': {
            'layers_local': LAYERS_LOCAL, 'layers_global': LAYERS_GLOBAL, 'local_window': WINDOW,
            'query_heads': Q_HEADS, 'KV_heads': KV_HEADS, 'K_dim': KEY_DIM, 'V_dim': VALUE_DIM,
            'KV_element_bytes': KV_ELEMENT_BYTES, 'batch': 1,
            'rows': attention_rows,
            'scope': 'Analytic dense QK and PV arithmetic for grouped shared KV, with no logits/weight reads, no softmax, scheduling, host costs, KV writes or achieved implementation rate. Read ms is an optimistic floor, not an estimated end-to-end time.',
        },
        'provider_analytic_crosscheck': crosscheck_analytic_sibling(attention_rows),
    }


if __name__ == '__main__':
    print(json.dumps(report(), indent=2, allow_nan=False))
