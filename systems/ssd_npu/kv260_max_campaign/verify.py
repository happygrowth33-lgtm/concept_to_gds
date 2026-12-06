"""Verify immutable benchmark inputs and archived evidence digests."""
import hashlib
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
EXPECTED_CONTRACT = 'f7b0db97130fc019d865eb868a32c31247fd443d51b43c5500c2547ca8ade95c'


def check(path, expected):
    if not path.resolve().is_relative_to(REPO) or not path.is_file():
        raise ValueError(f'missing or external evidence: {path}')
    computed = hashlib.sha256(path.read_bytes()).hexdigest()
    if computed != expected:
        raise ValueError(f'evidence digest mismatch: {path}')


def check_usage(event, seen_messages):
    report = json.loads((REPO / event['evidence'][0]['path']).read_text())
    if report['meter_identity'] != event['meter_identity']:
        raise ValueError('meter identity mismatch')
    if report['provider'] == 'claude':
        rows = report['messages']
        parts = ['input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens', 'output_tokens']
        total_name = 'total_inclusive'
        detail_name = 'total_engineering_tokens'
        usages = rows
    elif report['provider'] == 'Antigravity CLI':
        rows = report['per_message']
        parts = ['input_tokens', 'cache_read_tokens', 'output_tokens']
        total_name = 'known_input_cache_read_plus_output'
        detail_name = 'reported_input_cache_read_plus_output'
        usages = [row['usage'] for row in rows]
    elif report['provider'] == 'Codex':
        rows = report['messages']
        parts = ['input_tokens', 'output_tokens']
        total_name = 'total_tokens'
        detail_name = 'total_engineering_tokens'
        usages = [row['usage'] for row in rows]
        groups = {}
        for row in rows:
            usage = row['usage']
            if usage['total_tokens'] != usage['input_tokens'] + usage['output_tokens']:
                raise ValueError('invalid native inclusive token total')
            if (usage['cached_input_tokens'] > usage['input_tokens']
                    or usage['reasoning_output_tokens'] > usage['output_tokens']):
                raise ValueError('invalid native subset')
            if not (report['interval_start_exclusive_utc'] < row['timestamp_utc']
                    <= report['interval_end_inclusive_utc']):
                raise ValueError('receipt outside campaign reporting interval')
            group = groups.setdefault(row['role'], [])
            group.append(row)
        if groups.keys() != report['by_role'].keys():
            raise ValueError('role set mismatch')
        for role, receipts in groups.items():
            summary = report['by_role'][role]
            if (summary['unique_responses'] != len(receipts)
                    or summary['models'] != sorted({r['model'] for r in receipts})):
                raise ValueError('role receipt count or models mismatch')
            for key, value in summary['usage'].items():
                if sum(r['usage'][key] for r in receipts) != value:
                    raise ValueError(f'role subtotal mismatch: {role}, {key}')
    else:
        raise ValueError(f"unknown report format for {report['provider']}")
    if len(rows) != report['unique_messages']:
        raise ValueError('message count mismatch')
    for row in rows:
        identity = report['provider'], row['message_sha256']
        if identity in seen_messages:
            raise ValueError('repeated native message in engineering usage')
        seen_messages.add(identity)
    for key, reported in report['usage'].items():
        if key == total_name:
            continue
        components = [u[key] for u in usages]
        if any(x is not None and (type(x) is not int or x < 0) for x in components):
            raise ValueError(f'invalid token component: {key}')
        observed = None if None in components else sum(components)
        if observed != reported:
            raise ValueError(f'token component mismatch: {key}')
    total = sum(report['usage'][key] for key in parts)
    if total != report['usage'][total_name] or total != event['details'][detail_name]:
        raise ValueError('token subtotal mismatch')
    return total


def main():
    contract_path = HERE / 'contract.json'
    check(contract_path, EXPECTED_CONTRACT)
    spec = json.loads(contract_path.read_text())
    for name, digest in spec['references_sha256'].items():
        check(HERE / name, digest)
    check(HERE / 'transport-v1.md', spec['transport_sha256'])
    event_ids = set()
    session_ids = set()
    references = 0
    messages = set()
    observed_tokens = 0
    for line in (HERE / 'events.jsonl').read_text().splitlines():
        event = json.loads(line)
        event_id = event['event_id']
        if event_id in event_ids:
            raise ValueError(f'duplicate event: {event_id}')
        event_ids.add(event_id)
        session = event.get('meter_identity')
        if session:
            if session in session_ids:
                raise ValueError(f'duplicate accounting session: {session}')
            session_ids.add(session)
        for ref in event['evidence']:
            check(REPO / ref['path'], ref['sha256'])
            references += 1
        if session:
            observed_tokens += check_usage(event, messages)
    print(f'OK: contract, {len(event_ids)} events, {references} evidence references, '
          f'{len(session_ids)} metered engineering receipt sets, {observed_tokens:,} observed engineering tokens')


if __name__ == '__main__':
    main()
