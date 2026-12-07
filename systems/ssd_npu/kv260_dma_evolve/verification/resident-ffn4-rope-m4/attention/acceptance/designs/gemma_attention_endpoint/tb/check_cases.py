"""Authenticate native inputs and independent target-corrected expected outputs."""
import hashlib
import sys
from pathlib import Path
manifest=Path(__file__).resolve().parents[1]/'evidence/cases.sha256'
for entry in manifest.read_text().splitlines():
    expected,filename=entry.split()
    path=Path(sys.argv[1])/filename
    if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
        raise SystemExit(f'fixture mismatch: {path}')
