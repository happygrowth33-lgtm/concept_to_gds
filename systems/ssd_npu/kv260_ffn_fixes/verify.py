"""Check artifact integrity, receipt scopes and provider-specific accounting."""
import csv
import hashlib
import subprocess
import sys
import json
from math import isclose
from pathlib import Path
from datetime import datetime

HERE = Path(__file__).resolve().parent

def validate_usage():
    seen = set()
    totals = {}
    for path in sorted((HERE / 'usage').glob('fix*.json')):
        report = json.loads(path.read_text())
        records = report['records']
        subtotal = 0
        for key in report['additive_components']:
            known = [r['usage'][key] for r in records if r['usage'].get(key) is not None]
            assert all(type(v) is int and v >= 0 for v in known)
            assert sum(known) == report['known_additive_subtotals'][key]
            assert len(records) - len(known) == report['missing_additive_fields_by_count'][key]
            subtotal += sum(known)
        assert subtotal == report['known_engineering_tokens']
        assert len(records) == report['receipt_count']
        for r in records:
            identity = report['provider'], r['response_sha256']
            assert identity not in seen
            seen.add(identity)
        start = datetime.fromisoformat(report['first_task_event_utc'])
        last = datetime.fromisoformat(report['last_attributable_observation_utc'])
        assert isclose((last-start).total_seconds(),report['observed_wall_span_s'],abs_tol=.002)
        totals[report['study']] = subtotal
    summary = json.loads((HERE / 'usage/totals.json').read_text())
    assert sum(totals.values()) == summary['all_implementation_calls']['known_engineering_tokens']
    assert sum(v for name,v in totals.items() if 'fallback' not in name) == summary['primary_implementation_only']['known_engineering_tokens']
    return totals

def validate_results():
    for script in ('fix2/audit.py', 'fix2/guarded/audit_guard.py'):
        subprocess.run([sys.executable, HERE / script], check=True)
    runs = HERE / 'integration/runs'
    def result(candidate):
        return json.loads((runs / candidate / 'result.json').read_text())
    baseline = result('baseline')['runs']
    for candidate in ('baseline', 'fix1', 'fix2', 'fix2-guarded', 'combo'):
        cases = result(candidate)['runs']
        assert len(cases) == len(baseline) == 6
        for row, ref in zip(cases, baseline):
            for field in ('lanes', 'seeded_stalls', 'stream_bytes', 'q40_rows_verified', 'q40_values_sha256'):
                assert row[field] == ref[field], (candidate, field)
        verdicts = result('boundary-'+candidate)['cases']
        assert len(verdicts) == 4
        if candidate in ('baseline','fix2'):
            assert all(v['accepted_delta'] == 1 and v['simulator_exit'] != 0 for v in verdicts)
        else:
            assert all(v['status'] == 'pass' and v['simulator_exit'] == 0 for v in verdicts)
    for name in ('prefill-fix3-1','prefill-fix3-3-tail','prefill-fix3-4','prefill-fix3-8'):
        for r in result(name)['batches']:
            assert r['outputs'] == 4096*r['batch'] and r['weight_beats'] == 174080
    model = HERE/'model'
    trace = HERE.parent/'kv260_max_campaign/evidence/khh1-img-02-213m-model/model/runs.jsonl'
    args = [trace, runs/'prefill-scalar-8/result.json', runs/'prefill-fix3-1/result.json',
            model/'replay/B4/result.json', model/'replay/B6/result.json', runs/'prefill-fix3-8/result.json']
    assert subprocess.check_output([sys.executable, model/'interpretation.py',*args]) == (model/'application-rate.md').read_bytes()


def validate_routes():
    for file in sorted((HERE/'physical').glob('*/summary.json')):
        report = json.loads(file.read_text())
        if 'sweep' not in report:
            continue
        with (file.parent/'sweep.tsv').open() as f:
            rows = list(csv.DictReader(f, delimiter='\t'))
        assert len(rows) == len(report['sweep'])
        assert 'checking unconstrained_internal_endpoints (0)' in (file.parent/'coverage.rpt').read_text()
        for raw, recorded in zip(rows, report['sweep']):
            period = raw['period_ns']
            lines = (file.parent/('timing-'+period.replace('.','_')+'.rpt')).read_text().splitlines()
            header = next(i for i, line in enumerate(lines) if line.lstrip().startswith('WNS(ns)'))
            data = lines[header + 2].split()
            slacks = [float(data[i]) for i in (0, 4, 8)]
            assert slacks == [recorded[k] for k in ('worst_setup_ns','worst_hold_ns','worst_pulse_width_ns')]
            passing = min(slacks) >= 0 and all(int(data[i])==0 for i in (2,6,10))
            assert passing == recorded['all_sta_met'] and float(period) == recorded['period_ns']

def main():
    lines = (HERE / 'ARTIFACTS.sha256').read_text().splitlines()
    for line in lines:
        digest, name = line.split(maxsplit=1)
        path = HERE / name
        assert path.resolve().is_relative_to(HERE) and hashlib.sha256(path.read_bytes()).hexdigest()==digest, name
    validate_results()
    validate_routes()
    print(f'PASS {len(lines)} artifact hashes; deduplicated engineering token lower bounds {validate_usage()}')

if __name__ == '__main__':
    main()
