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
    print(f'OK: contract, {len(event_ids)} events, {references} evidence references, '
          f'{len(session_ids)} metered engineering sessions')


if __name__ == '__main__':
    main()
