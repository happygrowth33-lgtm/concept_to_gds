"""Run three bounded real img03 producer/consumer replays. Outputs are private."""
import argparse
import csv
import hashlib
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("campaign", type=Path)
parser.add_argument("out", type=Path)
args = parser.parse_args()
root, out = args.campaign.resolve(), args.out.resolve()
out.mkdir(exist_ok=False)
stage = root / "physical/resident-ffn4-rope-m4-img03-stage"
fixture = root / "full16-run/fixture"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check(path, expected):
    if digest(path) != expected:
        raise ValueError(f"unexpected {path.name}")


def words(name, data):
    assert len(data) % 16 == 0
    (out / name).write_text("".join(data[i:i+16][::-1].hex() + "\n" for i in range(0, len(data), 16)))


def run(cmd):
    subprocess.run(cmd, cwd=out, check=True)


check(stage/"SHA256SUMS", "2fe058cf996587e5dedb6f059fa1a9baf79c22433a06452720376e83d0150dac")
for line in (stage/"SHA256SUMS").read_text().splitlines():
    sha, name = line.split(maxsplit=1)
    check(stage/name, sha)
matrix = root / "full-runtime-data/segments/projections.bin"
check(matrix, "f32668d690a946517d499483e16e8ce6fab60181ab737def5b4a87342bdc09d1")
with matrix.open("rb") as f:
    f.seek(870400)
    words("weights.hex", f.read(696320))
native = root / "ffn4-exact-run/fixtures/op16-blk.0.attn_q.weight"
for pc, source, name, sha in [
    (4, "act.bin", "act.hex", "71d7a6836e96ef76cd081586290e3f277c453680929527dda0af69591a254303"),
    (5, "gate.bin", "output.hex", "c5870b17f9c814ba0cf8bcc594835f508a8e42e306c27d6970a5d9690213e9a0"),
]:
    check(native/source, sha)
    check(fixture/f"watch-9079-{pc}.bin", sha)
    words(name, (native/source).read_bytes())

trace = root / "full16-lines1-24-12-run/decode-local.csv"
check(trace, "5fc911d9e73f6a3dcc0bf9cc004d3b9fd2016d039f7ac5750bedc5cdd1cfe895")
writes, consumers = [], []
with trace.open() as f:
    for r in csv.DictReader(f):
        pc, address = int(r["pc"]), int(r["address"])
        if pc == 4 and r["event"] == "w":
            writes.append(address)
        if pc in (8, 11, 14, 17) and r["event"] == "r" and 0x20004000 <= address < 0x20005000:
            consumers.append((pc, (address-0x20004000)//16))
assert writes == list(range(0x20003000,0x200032b0,16))
assert {x[1] for x in consumers} == set(range(256))
(out/"consumers.txt").write_text("".join(f"{pc} {idx}\n" for pc,idx in consumers))
for p in (stage/"memory").glob("gelu*.hex"):
    shutil.copyfile(p, out/p.name)
numbers = [7, 8, *range(12,23), 45, 46, 47, 49, 51, 52, 53, 54, 55, 57]
sources = [next((stage/"rtl").glob(f"{i:03}_*")) for i in numbers]
run(["verilator","--binary","--timing","-j","2","-Wno-fatal","--top-module","scratch_tb",
     "-I"+str(stage/"include"),*(str(p) for p in sources),str(HERE/"aperture.sv"),str(HERE/"scratch_tb.sv")])
for mode in range(3):
    run([str(out/"obj_dir/Vscratch_tb"),f"+inject={mode}"])
