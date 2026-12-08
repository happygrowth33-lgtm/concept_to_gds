"""Replay the imported mutant source files independently under Icarus Verilog."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

def sha(data):
    return hashlib.sha256(data).hexdigest()

def check(rtl, bench):
    with tempfile.TemporaryDirectory() as t:
        p=Path(t)
        (p/"bench.sv").write_bytes(bench)
        subprocess.run(["iverilog","-g2012","-s","transport_tb","-o",p/"test",rtl,p/"bench.sv"],check=True)
        r=subprocess.run(["vvp",p/"test"],capture_output=True,text=True)
        first=r.stdout.removeprefix(str(p)+"/").replace(str(p)+"/","").splitlines()[0]
        if r.returncode and not first.startswith("FATAL:"):
            raise ValueError("Simulator did not report a bench assertion")
        return {"exit":r.returncode,"first_observation":first}

def main():
    assets=Path(sys.argv[1]).resolve()
    out=Path(sys.argv[2])
    audit=Path(__file__).resolve().parent
    bench=(audit/"r19_transport_tb.sv").read_bytes()
    marker=b"        tick; reset=0; #1;\n"
    assert bench.count(marker)==1
    targeted=bench.replace(marker,marker+(audit/"targeted-cases.svh").read_bytes())
    data={}
    parts={"original":assets/"orig/gemma_tensor_axi.sv"}
    parts.update({p.parent.name:p for p in sorted((assets/"mut").glob("*/rtl.sv"))})
    assert len(parts)==12
    for name,p in parts.items():
        data[name]={"source_sha256":sha(p.read_bytes()),"r19":check(p,bench),"targeted_plus_r19":check(p,targeted)}
    assert data["original"]["r19"]["exit"]==data["original"]["targeted_plus_r19"]["exit"]==0
    assert all(x["targeted_plus_r19"]["exit"]!=0 for n,x in data.items() if n!="original")
    out.write_text(json.dumps({"simulator":subprocess.check_output(["iverilog","-V"],stderr=subprocess.DEVNULL,text=True).splitlines()[0],
                               "frozen_bench_revision":"6ff4c4c2722a0c18ddd1423c4e540c2abb2f7c51","frozen_bench_sha256":sha(bench),
                               "targeted_bench_sha256":sha(targeted),"cases":data},indent=2,sort_keys=True)+"\n")
if __name__=="__main__":
    main()
