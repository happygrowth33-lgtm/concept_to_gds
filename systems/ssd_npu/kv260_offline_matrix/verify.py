"""Replay the offline matrix without a device. No network or third-party libraries."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def replay():
    expected = json.loads((HERE / 'artifacts.json').read_text())
    for name, digest in expected.items():
        path = (HERE / name).resolve()
        if not path.is_relative_to(HERE) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'artifact digest mismatch: {name}')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        out = root / 'generated'
        subprocess.run([sys.executable, HERE / 'analytic/model.py', out], check=True)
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
    print(f'PASS: {len(expected)} file digests, analytical matrix and calibrated physical references')


if __name__ == '__main__':
    replay()
