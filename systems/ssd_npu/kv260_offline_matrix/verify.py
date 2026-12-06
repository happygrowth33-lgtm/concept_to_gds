"""Replay the offline matrix without a device. No network or third-party libraries."""
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def measured_usage():
    messages = set()
    aggregate_sessions = set()
    receipt_sessions = set()
    total = 0
    for path in sorted((HERE / 'usage').glob('*.json')):
        report = json.loads(path.read_text())
        usage = report['usage']
        provider = report['provider']
        session = provider, report['session_sha256']
        if session in aggregate_sessions:
            raise ValueError(f'double counted session: {path}')
        if 'messages' in report:
            receipt_sessions.add(session)
            for message in report['messages']:
                identity = provider, message['message_sha256']
                if identity in messages:
                    raise ValueError(f'double counted response: {path}')
                messages.add(identity)
            for key in report['additive_token_fields']:
                if sum(m['usage'][key] for m in report['messages']) != usage[key]:
                    raise ValueError(f'wrong response subtotal: {path}, {key}')
        else:
            if session in receipt_sessions:
                raise ValueError(f'aggregate overlaps message receipts: {path}')
            aggregate_sessions.add(session)
        subtotal = sum(usage[k] for k in report['additive_token_fields'])
        if subtotal != usage['known_total_tokens']:
            raise ValueError(f'wrong provider total: {path}')
        total += subtotal
    return total


def check_kernel_routes():
    for path in sorted((HERE / 'physical').glob('*registered*/summary.json')):
        summary = json.loads(path.read_text())
        with (path.parent / 'kernel-sweep.tsv').open() as table:
            internal = list(csv.DictReader(table, delimiter='\t'))
        with (path.parent / 'sweep.tsv').open() as table:
            wrapped = list(csv.DictReader(table, delimiter='\t'))
        if len(internal) != len(wrapped) or len(internal) != len(summary['sweep']):
            raise ValueError(f'inconsistent sweep length: {path}')
        for measured, kernel, top in zip(summary['sweep'], internal, wrapped):
            period = top['period_ns']
            report = path.parent / ('timing-' + period.replace('.', '_') + '.rpt')
            lines = report.read_text().splitlines()
            heading = next(i for i, line in enumerate(lines) if line.lstrip().startswith('WNS(ns)'))
            record = lines[heading + 2].split()
            slacks = [float(record[i]) for i in (0, 4, 8)]
            passing = min(slacks) >= 0 and all(int(record[i]) == 0 for i in (2, 6, 10))
            if (float(period) != measured['period_ns'] or period != kernel['period_ns']
                    or slacks != [measured['worst_setup_ns'], measured['worst_hold_ns'],
                                  measured['worst_pulse_width_ns']]
                    or float(kernel['setup_ns']) != measured['dut_internal_setup_ns']
                    or float(kernel['hold_ns']) != measured['dut_internal_hold_ns']
                    or passing != measured['all_sta_met']):
                raise ValueError(f'registered kernel timing disagrees with raw report: {report}')


def replay():
    check_kernel_routes()
    subprocess.run([sys.executable, HERE / 'ffn-roofline-review/peers/check.py'], check=True)
    expected = json.loads((HERE / 'artifacts.json').read_text())
    for name, digest in expected.items():
        path = (HERE / name).resolve()
        if not path.is_relative_to(HERE) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'artifact digest mismatch: {name}')
    for experiment in ('second-attempt', 'wider-accumulator'):
        trace = HERE / 'attention' / experiment / 'build_rtl/rtl_trace.jsonl'
        subprocess.run([sys.executable, HERE / 'review/check-schedule.py', trace], check=True)
    qk = HERE / 'qk-datapath'
    score_reports = json.loads((qk / 'results/metrics.json').read_text())['simulation']
    if len(score_reports) != 18:
        raise ValueError('expected 18 QK simulation reports')
    for name, verdict in score_reports.items():
        transcript = (qk / 'recorded' / name).read_text()
        if not verdict.startswith('RESULT PASS ') or verdict not in transcript:
            raise ValueError(f'QK simulation result differs: {name}')
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        root = workspace / 'build/campaign'
        root.mkdir(parents=True)
        out = root / 'generated'
        subprocess.run([sys.executable, HERE / 'analytic/model.py', out, HERE / 'analytic/review-input.json'], check=True)
        for name in ['matrix.json', 'attention.csv', 'kernels.csv']:
            if (out / name).read_bytes() != (HERE / 'analytic' / name).read_bytes():
                raise ValueError(f'analytical replay differs: {name}')
        review = root / 'offline-matrix/review/check.py'
        review.parent.mkdir(parents=True)
        shutil.copy(HERE / 'review/check.py', review)
        (root / 'offline-matrix/analytic').symlink_to(HERE / 'analytic')
        for image in ('khh1-img-01', 'khh1-img-02-213m'):
            (root / image).mkdir()
            (root / image / 'physical').symlink_to(HERE.parent / 'kv260_max_campaign/evidence' / (image + '-model'))
        rebuilt = json.loads(subprocess.check_output([sys.executable, review]))
        if rebuilt != json.loads((HERE / 'review/results.json').read_text()):
            raise ValueError('physical-reference replay differs')
        product = root / 'offline-matrix/product-rate/comparison.py'
        product.parent.mkdir()
        shutil.copy(HERE / 'product-rate/comparison.py', product)
        profile = workspace / 'build/kv260-gemma-profile/systems/ssd_npu/gemma_profile/evidence/profile.json'
        profile.parent.mkdir(parents=True)
        shutil.copy(HERE / 'product-rate/historical-profile.json', profile)
        modeled = json.loads(subprocess.check_output([sys.executable, product]))
        if modeled != json.loads((HERE / 'product-rate/comparison.json').read_text()):
            raise ValueError('per-request product-rate projection differs')
        shadow = root / 'offline-matrix/shadow'
        shutil.copytree(HERE / 'shadow', shadow)
        (shadow.parent / 'projections').symlink_to(HERE / 'projections')
        reference = workspace / 'build/claude-kv260-compute/capture-data'
        reference.parent.mkdir()
        reference.symlink_to(HERE / 'shadow/reference')
        subprocess.run([sys.executable, shadow / 'check.py'], stdout=subprocess.PIPE, check=True)
        if json.loads((shadow / 'results.json').read_text()) != json.loads((HERE / 'shadow/results.json').read_text()):
            raise ValueError('fixed-point substitution replay differs')


    print(f'PASS: {len(expected)} file digests, physical-reference and product-rate replay, '
          f'{measured_usage():,} engineering tokens in available receipt sets')


if __name__ == '__main__':
    replay()
