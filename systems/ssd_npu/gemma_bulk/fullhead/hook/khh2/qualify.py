"""Replay the frozen Gemma test in an ARM software device and bind its four-port artifacts."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
for key in ("runtime", "model", "mock", "oracle", "holdout", "output"):
    parser.add_argument(key, type=Path)
parser.add_argument("--completed-raw", type=Path,
                    help="package an already completed run of ../qualify_mock.py with these binaries")
args = parser.parse_args()
def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
        return h.hexdigest()

with tempfile.TemporaryDirectory() as tmp:
    raw = args.completed_raw or Path(tmp) / "raw.json"
    if not args.completed_raw:
        subprocess.run([sys.executable, str(here.parent / "qualify_mock.py"),
                        args.runtime, args.model, args.mock, args.oracle,
                        args.holdout, raw], check=True)
    data = json.loads(raw.read_text())
    exe = Path(tmp) / "test_merge"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", str(here / "test_merge.c"),
                    "-o", exe], check=True)
    merge_result = subprocess.check_output([exe], text=True).strip()
for name, expected in data["runtime"].items():
    if digest(args.runtime / name) != expected:
        raise ValueError(f"Runtime digest changed: {name}")
if digest(args.model) != data["model_sha256"]:
    raise ValueError("model digest changed")
if len(data["runs"]) != 14:
    raise ValueError("missing completed test runs")
trials = { (r["prompt"], r["mode"]) for r in data["runs"] if r.get("exact_tokens_and_bytes") }
expected = {(p, mode) for p in ("short", "storage", "holdout")
            for mode in ("control", "qualified", "certified", "uncertain")}
if trials != expected or {r["fault"] for r in data["runs"] if r.get("rejected")} != {"transport", "false_cert"}:
    raise ValueError("incomplete equivalence tests")
data.update(environment="ARM64 Linux VM, KHH2 software device; no physical throughput measured",
            mock_sha256=digest(args.mock), oracle_sha256=digest(args.oracle),
            holdout_sha256=digest(args.holdout), ordered_merge_fixture=merge_result,
            partitions=4, rows_per_partition=65536, beats_per_partition=2785323)
args.output.write_text(json.dumps(data, indent=2) + "\n")
