#!/usr/bin/env python3
"""Counterfactual head replacement and FFN break-even from archived traces."""

import hashlib
import json
import statistics
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
CAMPAIGN = Path(__file__).resolve().parents[2]
PHYSICAL = CAMPAIGN / 'khh1-img-02-213m' / 'physical'
TRACE = PHYSICAL / 'model' / 'runs.jsonl'
OLD_PROFILE = REPO / 'build/kv260-gemma-profile/systems/ssd_npu/gemma_profile/evidence/profile.json'
BANDWIDTHS = (6.75, 10.0, 12.8)
PROMPTS = ('short', 'storage')
ROUNDS = (1, 2, 3)
HEAD_WEIGHTS = 262144 * 640 // 32 * 34
MEASURED_HEAD_BYTES = HEAD_WEIGHTS + 2 * 688
PREDICTED_HEAD_BYTES = HEAD_WEIGHTS + 4 * 688
FFN_MACS = 18 * 3 * 640 * 2048
FFN_WEIGHTS = FFN_MACS // 32 * 34
NATIVE_IN_BYTES = 640 * 4
NATIVE_MID_BYTES = 2048 * 4
TARGET_GAIN = 0.03


def load(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def actual_requests():
    rows = {}
    for line in TRACE.read_text().splitlines():
        request = json.loads(line)
        if request['round'] == 0:
            continue
        key = (request['arm'], request['prompt'], request['round'])
        if (key in rows or len(request['output_ids']) != 16
                or not 0 < request['ttft_s'] < request['elapsed_s']):
            raise ValueError(f'Invalid request {key}')
        rows[key] = request
    search = [(r, p) for r in ROUNDS for p in PROMPTS]
    if set(rows) != {(a, p, r) for a in ('pl', 'external_cpu', 'control') for r, p in search}:
        raise ValueError('Expected exactly six requests for each measured arm')
    timed = []
    for round_id, prompt in search:
        request = rows['pl', prompt, round_id]
        for arm in ('external_cpu', 'control'):
            control = rows[arm, prompt, round_id]
            if any(control[k] != request[k] for k in ('output_ids', 'prompt_ids', 'delivered_hex')):
                raise ValueError(f'Measured output mismatch {arm}/{round_id}/{prompt}')
        d = request['dma']
        for phase, count in (('prefill', 1), ('decode', 15)):
            if (d[phase]['calls'], d[phase]['bytes'], request['hook'][phase]['certified']) != (
                    count, count * MEASURED_HEAD_BYTES, count):
                raise ValueError(f'Measured head geometry mismatch {round_id}/{prompt}/{phase}')
        timed.append({
            'round': round_id, 'prompt': prompt, 'elapsed_s': request['elapsed_s'], 'ttft_s': request['ttft_s'],
            'prefill_head_ioctl_s': d['prefill']['ioctl_ns'] / 1e9,
            'decode_head_ioctl_s': d['decode']['ioctl_ns'] / 1e9,
            'elapsed_external_cpu_s': rows['external_cpu', prompt, round_id]['elapsed_s'],
            'elapsed_control_s': rows['control', prompt, round_id]['elapsed_s'],
        })
    return timed, rows


def rates(requests):
    by_round = [32 / sum(x['elapsed_s'] for x in requests if x['round'] == r) for r in ROUNDS]
    decode_s = sum(x['elapsed_s'] - x['ttft_s'] for x in requests)
    return {'round_E2E_tok_s': by_round, 'median_round_E2E_tok_s': statistics.median(by_round),
            'pooled_post_first_mean_ms': decode_s / 90 * 1e3, 'pooled_post_first_tok_s': 90 / decode_s}


def projected_requests(actual, sec_per_head):
    def project(r):
        candidate = dict(r)
        candidate['ttft_s'] += sec_per_head - r['prefill_head_ioctl_s']
        candidate['elapsed_s'] += 16 * sec_per_head - r['prefill_head_ioctl_s'] - r['decode_head_ioctl_s']
        if not 0 < candidate['ttft_s'] < candidate['elapsed_s']:
            raise ValueError('Projected timeline invalid')
        return candidate
    return [project(r) for r in actual]


def ffn_break_even(actual, bw, command_overhead_ms):
    # Bound how much replaced CPU work the new operator has to remove. Prefill is unchanged.
    fraction = TARGET_GAIN / (1 + TARGET_GAIN)
    decode_step_margin = 1000 * fraction * sum(r['elapsed_s'] - r['ttft_s'] for r in actual) / 90
    e2e_step_margin = [1000 * fraction * sum(r['elapsed_s'] for r in actual if r['round'] == i) / 30
                      for i in ROUNDS]
    data = []
    for strategy, commands, edge_bytes in (
        ('fused_per_layer_host_fp32_io', 18, 18 * 2 * NATIVE_IN_BYTES),
        ('three_projections_per_layer_host_fp32_io', 54, 18 * (3 * NATIVE_IN_BYTES + 3 * NATIVE_MID_BYTES)),
    ):
        logical_bytes = FFN_WEIGHTS + edge_bytes
        stream_ms = logical_bytes / (bw * 1e6)
        command_ms = commands * command_overhead_ms
        optimistic_replacement = stream_ms + command_ms
        data.append({
            'scheme': strategy, 'assumed_payload_GB_s': bw, 'commands_per_decode_step': commands,
            'logical_host_activation_result_bytes_per_decode_step': edge_bytes,
            'total_stream_bytes_per_decode_step': logical_bytes,
            'min_stream_ms': stream_ms, 'assumed_command_ms_per_call': command_overhead_ms,
            'assumed_serial_command_ms': command_ms,
            'host_stage_to_replace_ms_for_3pct_pooled_post_first': optimistic_replacement + decode_step_margin,
            'host_stage_to_replace_ms_for_3pct_E2E_per_round': [optimistic_replacement + margin
                                                               for margin in e2e_step_margin],
            'scope': 'Optimistic max-overlapped compute floor. Add exposed compute, synchronization, conversion, GELU/activation handling, and other traffic if outside this cost.',
        })
    return data


def report():
    actual, raw = actual_requests()
    physical_clock = load(PHYSICAL / 'quiescence-start.json')['pl0_ref_hz'] * 32 / 15
    ioctl = sum(r['prefill_head_ioctl_s'] + r['decode_head_ioctl_s'] for r in actual)
    cycles = sum(raw['pl', p, r]['dma'][phase]['cycles'] for r in ROUNDS for p in PROMPTS
                 for phase in ('prefill', 'decode'))
    overhead_s = (ioctl - cycles / physical_clock) / 96
    if not 0 < overhead_s < 0.0002:
        raise ValueError('Unexpected measured interface overhead')
    measured = rates(actual)
    projections = []
    for bw in BANDWIDTHS:
        head_s = PREDICTED_HEAD_BYTES / (bw * 1e9) + overhead_s
        projected = projected_requests(actual, head_s)
        score = rates(projected)
        deltas = [new / old - 1 for new, old in zip(score['round_E2E_tok_s'], measured['round_E2E_tok_s'])]
        score.update(assumed_payload_GB_s=bw, projected_ioctl_ms_per_head=head_s * 1000,
                     projected_payload_ms_per_head=(head_s - overhead_s) * 1000,
                     projected_E2E_paired_pct_vs_measured=[100 * d for d in deltas],
                     projected_E2E_median_paired_pct_vs_measured=100 * statistics.median(deltas),
                     projected_post_first_pct_vs_measured=100 * (score['pooled_post_first_tok_s'] /
                                                               measured['pooled_post_first_tok_s'] - 1),
                     nominal_3pct_E2E_gate_in_projection=(all(d > 0 for d in deltas)
                                                              and statistics.median(deltas) >= TARGET_GAIN),
                     estimated_requests=projected)
        projections.append(score)

    old = load(OLD_PROFILE)
    old_decode = old['phase']['decode']
    old_ffn = {k: old_decode[k]['ms_per_forward'] for k in ('gate', 'up', 'down')}
    return {
        'basis': 'Counterfactual, same measured KHH1 search requests, no KHH2 board timing. Exactly 1 prefill and 15 post-first head calls per request.',
        'source_trace_sha256': digest(TRACE), 'source_requests': actual,
        'observed_pooled_ioctl_ms_per_head': ioctl * 1000 / 96,
        'observed_pooled_setup_and_completion_ms_excl_fabric_per_head': overhead_s * 1000,
        'old_measured_head_bytes': MEASURED_HEAD_BYTES, 'new_model_head_bytes': PREDICTED_HEAD_BYTES,
        'observed_KHH1_213': measured, 'predictions': projections,
        'ffn_break_even': {
            'target_rate_gain_pct': TARGET_GAIN * 100, 'weights_bytes_per_decode_step': FFN_WEIGHTS,
            'MACs_per_decode_step': FFN_MACS,
            'rule': 'T_old_FFN >= T_new_FFN + (0.03/1.03) * observed_seconds / replaced_decode_steps; same workload, prefill held fixed.',
            'new_time_parameterization': 'At least (W + activations/results)/bandwidth + serial command time; hidden compute must keep up. Replace the transfer term with max(transfer, compute) only when overlapped; include other exposed costs.',
            'cases': [row for bw in BANDWIDTHS for cost in (0.0, overhead_s * 1000, 0.1)
                      for row in ffn_break_even(actual, bw, cost)],
            'previous_CPU_only_build_example': {
                'profile_sha256': digest(OLD_PROFILE), 'per_projection_ms': old_ffn,
                'sum_ms_per_decode_step': sum(old_ffn.values()),
                'scope': 'Different instrumented, older CPU-only runtime. Illustrates a budget only; do not subtract it from the current residual.'},
        },
    }


if __name__ == '__main__':
    print(json.dumps(report(), indent=2, allow_nan=False))
