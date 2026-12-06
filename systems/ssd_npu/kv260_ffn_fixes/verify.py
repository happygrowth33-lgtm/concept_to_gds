"""Check artifact integrity, receipt scopes and provider-specific accounting."""
import hashlib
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
    return totals

def main():
    lines = (HERE / 'ARTIFACTS.sha256').read_text().splitlines()
    for line in lines:
        digest, name = line.split(maxsplit=1)
        path = HERE / name
        assert path.resolve().is_relative_to(HERE) and hashlib.sha256(path.read_bytes()).hexdigest()==digest, name
    print(f'PASS {len(lines)} artifact hashes; deduplicated engineering token lower bounds {validate_usage()}')

if __name__ == '__main__':
    main()
