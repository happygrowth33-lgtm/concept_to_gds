"""Build complete native decoders from the two sealed physical stage archives."""
from pathlib import Path
import gzip
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile

HERE=Path(__file__).resolve().parent
D=Path("/Users/brian/Desktop/Project/Concept_To_GDS/build/kv260-gemma-dma-evolve")
RUN=D/"tier1-whole-request-run02"
PINS={"scalar":"f02db4b0d74e189701eb3d9f9c1e695faaa6603a4992c990b2645300dbad9f29",
      "tier1":"db341fb74a24fb87cd47c09222a603ac7b108bd7a4c9018e556b3fe1eb499a8f"}


def check(ok,msg):
    if not ok:raise ValueError(msg)


def sha(path):
    with path.open("rb") as src:return hashlib.file_digest(src,"sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def build(arm):
    path=RUN/arm
    path.mkdir()
    archive=path/"source.tar"
    if arm=="scalar":
        shutil.copyfile(D/"physical/resident-ffn4-rope-m4-img03-r2-stage.tar",archive)
    else:
        archive.write_bytes(gzip.decompress((HERE.parent/"tiers/r2/results/tier1-200.tar.gz").read_bytes()))
    check(sha(archive)==PINS[arm],"wrong archive")
    stage=path/"stage"
    with tarfile.open(archive) as tar:
        for member in tar:
            check(member.isfile() and not Path(member.name).is_absolute() and ".." not in Path(member.name).parts,"unsafe source")
            dest=stage/member.name
            dest.parent.mkdir(exist_ok=True,parents=True)
            with dest.open("xb") as out:out.write(tar.extractfile(member).read())
    for line in (stage/"SHA256SUMS").read_text().splitlines():
        digest,name=line.split()
        check(sha(stage/name)==digest,"wrong member "+name)
    for f in ("observed_decoder.sv","ffn_system.cpp","axi_memory.hpp"):shutil.copyfile(HERE/f,path/f)
    defs=["-DGQA_FOLDED_EXP","-DGQA_OUTPUT_LOOKAHEAD"]
    if arm=="tier1":defs.append("-DGEMMA_DUAL_HEAD")
    hardware=sorted(p for p in (stage/"rtl").iterdir() if p.name!="gemma_resident_top.v")
    args=["nice","-n","15","verilator","--cc","--exe","--build","-j","1","-O2","-Wno-fatal","--top-module","observed_decoder",
          "-CFLAGS",f"-std=c++17 -O2 -DDUAL_SIM={int(arm=='tier1')}","--Mdir",str(path/"obj"),
          "-I"+str(stage/"include"),*defs,*map(str,hardware),str(path/"observed_decoder.sv"),str(path/"ffn_system.cpp")]
    (path/"compile-argv.json").write_text(json.dumps(args,indent=2)+"\n")
    with (path/"compile.log").open("x") as log:
        subprocess.run(args,cwd=stage/"memory",stdout=log,stderr=subprocess.STDOUT,check=True)
    binary=path/"obj/Vobserved_decoder"
    info=dict(arm=arm,archive_sha256=sha(archive),manifest_sha256=sha(stage/"SHA256SUMS"),
              compiled_hdl_count=len(hardware),compiled_hdl={p.name:sha(p) for p in hardware},
              observed_top_sha256=sha(path/"observed_decoder.sv"),harness_sha256=sha(path/"ffn_system.cpp"),
              memory_model_sha256=sha(path/"axi_memory.hpp"),binary_sha256=sha(binary),
              archive_model_sha256=sha(path/"obj/Vobserved_decoder__ALL.a"),rom_sha256=sha(stage/"memory/deck.hex"),
              verilator=subprocess.check_output(["verilator","--version"],text=True).strip())
    (path/"binary.json").write_text(json.dumps(info,indent=2,sort_keys=True)+"\n")


if __name__=="__main__":
    build(sys.argv[1])
