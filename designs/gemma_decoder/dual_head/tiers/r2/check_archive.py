"""Verify candidate build inputs against committed identity. Never authorizes a physical bitstream."""
import argparse
import gzip
import io
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

from verify_stage import digest, verify

HERE=Path(__file__).resolve().parent
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("candidate",choices=["tier1-166.667","tier1-200","tier2-166.667","tier2-200"])
parser.add_argument("archive",type=Path)
parser.add_argument("--generated-wrapper",type=Path,help="check actual dual Vivado wrapper declarations when available")
args=parser.parse_args()
record=json.loads((HERE/"results/qualification.json").read_text())["stages"][args.candidate]
archive_hash=digest(args.archive)
if archive_hash==record["transport_gzip_sha256"]:
    payload=gzip.decompress(args.archive.read_bytes())
elif archive_hash==record["archive_sha256"]:
    payload=args.archive.read_bytes()
else:
    parser.error("source archive SHA-256 differs from selected candidate")
if hashlib.sha256(payload).hexdigest()!=record["archive_sha256"]:
    parser.error("source archive SHA-256 differs from selected candidate")
with tempfile.TemporaryDirectory() as temp:
    stage=Path(temp)
    # The complete archive hash is checked before extraction. Only the generated regular-file format is admitted.
    with tarfile.open(fileobj=io.BytesIO(payload),mode="r:") as tar:
        for member in tar:
            if not member.isfile() or Path(member.name).is_absolute() or ".." in Path(member.name).parts:
                parser.error("invalid archive member")
            dest=stage/member.name
            dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open("xb") as f:
                f.write(tar.extractfile(member).read())
    verify(stage,record["manifest_sha256"])
    if args.generated_wrapper:
        subprocess.run(["tclsh",stage/"ports.tcl",args.generated_wrapper,stage/"board-ports.txt"],check=True)
    print(f"PASS {args.candidate} source archive and all {record['members']} staged inputs")
