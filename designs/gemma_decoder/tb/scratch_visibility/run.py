"""Run the bounded img03 scheduler + embedding against direct DDR and R42, offline."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess

HERE = Path(__file__).resolve().parent
parser=argparse.ArgumentParser()
parser.add_argument("root",type=Path)
parser.add_argument("out",type=Path)
args=parser.parse_args()
root,out=args.root.resolve(),args.out.resolve()
out.mkdir(mode=0o700,exist_ok=False)
stage=root/"physical/resident-ffn4-rope-m4-img03-stage"
matrix=root/"full-runtime-data/segments/head.bin"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def words(path,data):
    path.write_text("".join(data[i:i+16][::-1].hex()+"\n" for i in range(0,len(data),16)))


assert sha(stage/"SHA256SUMS")=="2fe058cf996587e5dedb6f059fa1a9baf79c22433a06452720376e83d0150dac"
pins={name:h for h,name in (x.split(maxsplit=1) for x in (stage/"SHA256SUMS").read_text().splitlines())}
files=[next((stage/"rtl").glob(f"{i:03}_*")) for i in (0,5,8,9)]
for path in [*files,*(stage/"include").iterdir(),stage/"memory/deck.hex"]:
    assert sha(path)==pins[str(path.relative_to(stage))]
assert sha(matrix)=="f04e39f80b7a3c7a79a1d49782d7d271a0a625758f6d18693fa742fa6906701b"
subprocess.run(["iverilog","-g2012","-s","visibility_tb","-I",stage/"include","-o",out/"bench.vvp",
                *files,HERE.parent/"common_scratch/aperture.sv",HERE/"visibility_tb.sv"],check=True)
results=[]
for token,base in ((2,0x20000000),(577,0x20000000),(262143,0x20000010)):
    path=out/str(token)
    path.mkdir()
    shutil.copyfile(stage/"memory/deck.hex",path/"deck.hex")
    byte=token*680
    floor=byte&~255
    with matrix.open("rb") as f:
        f.seek(floor);source=f.read(1024)
    data=source[byte-floor:byte-floor+680]
    assert len(data)==680
    native=bytearray()
    for i in range(0,680,34):
        scale,=struct.unpack_from("<e",data,i)
        for code in struct.unpack_from("<32b",data,i+2):
            native.extend(struct.pack("<f",scale*code))
    if token==2:
        assert native==(root/"full16-run/fixture/watch-2-1.bin").read_bytes()
    words(path/"read.hex",source.ljust(1024,b"\0"))
    words(path/"expected.hex",native)
    for mode,fail in ((m,f) for f in (0,1,7,160) for m in (0,1,2)):
        cmd=["vvp",str(out/"bench.vvp"),f"+token={token}",f"+floor={0x10000000+floor:x}",
             f"+mode={mode}",f"+fail={fail}",f"+scratch={base:x}"]
        r=subprocess.run(cmd,cwd=path,capture_output=True,text=True)
        if r.returncode:
            raise RuntimeError(r.stdout+r.stderr)
        values=dict(x.split("=") for x in next(l for l in r.stdout.splitlines() if l.startswith("RESULT ")).split()[1:])
        results.append({k:int(v) for k,v in values.items()})
for token in (2,577,262143):
    rows=[r for r in results if r["token"]==token]
    assert rows[0]["op2_cycles"]-rows[1]["op2_cycles"]==1600
    for old,mirror in zip(rows[::3],rows[2::3]):
        assert all(old[k]==mirror[k] for k in old if k!="mode")
print(json.dumps({"stage_sha256sums":sha(stage/"SHA256SUMS"),"head_sha256":sha(matrix),"cases":results},indent=2))
