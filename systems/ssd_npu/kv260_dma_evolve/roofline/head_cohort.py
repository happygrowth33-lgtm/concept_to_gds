"""Independently check exact output, device counts and both host time boundaries."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

def check(raw, ports):
    system = Path(__file__).resolve().parents[2]
    oracle = json.loads((system / 'kv260_live_ffn/contract.json').read_text())['oracle']
    held = json.loads((system / 'kv260_max_campaign/evidence/replay/holdout.json').read_text())['response']
    observed = {}
    expected = {(r, a, n) for r in (1, 2, 3) for a in ('head', 'cpu') for n in ('short', 'storage')}
    expected.update({(0, 'head', 'holdout'), (0, 'cpu', 'holdout'), (-1, 'head', 'short')})
    for line in raw.read_text().splitlines():
        d = json.loads(line)
        rd, arm, n = d['round'], d['arm'], d['prompt']
        key = (rd, arm, n)
        if key not in expected or key in observed:
            raise ValueError('unexpected or duplicate request')
        if (not d['pinned'] or d['shadow'] != (rd == -1) or d['threads'] != 3 or
                d['batch_threads'] != 3 or not d['exact'] or d['eog'] or len(d['output_ids']) != 16):
            raise ValueError('scheduler or accuracy mismatch')
        if n == 'holdout':
            if d['prompt_ids'][1:] + d['output_ids'] != held['context'] or d['delivered_hex'] != held['response'].encode().hex():
                raise ValueError('held-out oracle mismatch')
        elif any(d[k] != oracle[n][k] for k in ('prompt_ids', 'output_ids', 'delivered_hex')):
            raise ValueError('search oracle mismatch')
        if not 0 < d['prefill_s'] <= d['ttft_s'] < d['elapsed_s'] < d['wall_s']:
            raise ValueError('broken time boundaries')
        if arm == 'head':
            for name, calls in [('warmup', 1), ('prefill', 1), ('decode', 15)]:
                h, = [v for v in d['device']['KHH_HOOK'] if v['phase'] == name]
                t, = [v for v in d['device']['KHH_DMA'] if v['phase'] == name]
                if ([int(h[k]) for k in ('calls', 'certified', 'errors', 'fallback', 'checked')] !=
                        [calls, calls, 0, 0, calls if rd == -1 else 0]):
                    raise ValueError('uncertified model execution')
                if (int(t['bytes']) != calls * (178257920 + 688 * ports) or
                        int(t['rows']) != calls * 262144 or min(int(t[k]) for k in ('cycles', 'ioctl_ns', 'driver_ns')) <= 0):
                    raise ValueError('device counter mismatch')
            tokens = [int(v['token']) for v in d['device']['KHH_DECISION'] if v['phase'] != 'warmup']
            if tokens != d['output_ids']:
                raise ValueError('physical decision and application disagree')
        observed[key] = d
    if set(observed) != expected:
        raise ValueError('incomplete cohort')
    by_arm = {}
    for arm in ('cpu', 'head'):
        stats = []
        for rd in (1, 2, 3):
            pair = [observed[rd, arm, n] for n in ('short', 'storage')]
            stats.append(dict(round=rd, in_process_tok_s=32/sum(d['elapsed_s'] for d in pair),
                              fresh_process_wall_tok_s=32/sum(d['wall_s'] for d in pair),
                              after_first_tok_s=30/sum(d['elapsed_s']-d['ttft_s'] for d in pair)))
        by_arm[arm] = dict(rounds=stats, medians={k:median(s[k] for s in stats) for k in stats[0] if k!='round'})
    return dict(ports=ports, raw_sha256=hashlib.sha256(raw.read_bytes()).hexdigest(), exact_requests=len(observed),
                timed_requests=12, arms=by_arm, elapsed_boundary='client inference timer; 16 delivered outputs per request',
                process_boundary='new process including load, setup, warmup, inference and teardown; page cache unspecified')

if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('runs', type=Path)
    cli.add_argument('--ports', type=int, choices=(2,4), required=True)
    args = cli.parse_args()
    print(json.dumps(check(args.runs, args.ports), indent=2))
