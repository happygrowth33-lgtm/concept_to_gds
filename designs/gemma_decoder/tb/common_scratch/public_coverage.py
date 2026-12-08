"""Rebuild the full coverage ledger using the immutable published RTL trace checkout."""
import gzip
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
archive = Path(sys.argv[1])
with tempfile.TemporaryDirectory() as work:
    root=Path(work)
    trace=root/"full16-lines1-24-12-run"
    fixture=root/"full16-run/fixture"
    stage=root/"physical/resident-ffn4-rope-m4-img03-stage"
    for p in (trace,fixture,stage):
        p.mkdir(parents=True)
    def expand(source, dest):
        with gzip.open(source,"rb") as f, dest.open("wb") as o:
            shutil.copyfileobj(f,o)
    for name in ("full.csv","axi.csv","logical.csv","decode-local.csv"):
        expand(archive/(name+".gz"),trace/name)
    expand(here/"deck.json.gz",stage/"deck.json")
    expand(here/"expected.tsv.gz",fixture/"expected.tsv")
    shutil.copyfile(here/"arenas.tsv",fixture/"arenas.tsv")
    subprocess.run([sys.executable,str(here/"coverage.py"),str(root)],check=True)
