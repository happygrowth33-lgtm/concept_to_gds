"""Compile host instrumentation against the supplied driver and run on the pinned GGUF."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import tempfile


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("driver",type=Path);p.add_argument("model",type=Path)
    args=p.parse_args()
    here=Path(__file__).resolve().parent
    geometry=json.loads((here/"evidence/geometry.json").read_text())
    assert sha(args.model)==geometry["model_sha256"]
    paths=("prj4.h","prj4_resident.h","catalog.inc","command.inc","transfer.inc","copy_weight.inc","resident.inc","resident_ioctl.inc")
    with tempfile.TemporaryDirectory() as t:
        temp=Path(t)
        cc=["cc","-std=gnu11","-O2","-Wall","-Wextra","-Werror","-Wno-unused-parameter","-Wno-deprecated-declarations","-fsanitize=address,undefined"]
        if platform.system()=="Darwin":
            (temp/"linux").mkdir()
            (temp/"linux/types.h").write_text("#include <stdint.h>\ntypedef uint32_t __u32; typedef uint64_t __u64;\n#define __aligned_u64 uint64_t __attribute__((aligned(8)))\n")
            (temp/"linux/ioctl.h").write_text("#include <sys/ioctl.h>\n")
        cc.extend(["-I",str(temp),"-I",str(args.driver),str(here/"probe.c"),"-o",str(temp/"probe"),"-lm"])
        if platform.system()!="Darwin":cc.append("-lcrypto")
        subprocess.run(cc,check=True)
        with (here/"evidence/shards.csv").open() as f:
            rows=[r for r in csv.DictReader(f) if r["port"]=="0"]
        (temp/"descriptors").write_text("".join(f'{r["gguf_offset"]} {4*int(r["rows"])} {r["q8_blocks"]}\n' for r in rows))
        data=json.loads(subprocess.check_output([temp/"probe",args.model,temp/"descriptors"]))
        data["driver_sha256"]={name:sha(args.driver/name) for name in paths}
        data["model_sha256"]=geometry["model_sha256"]
        print(json.dumps(data,indent=2))


if __name__=="__main__":main()
