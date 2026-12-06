"""Exercise disrupted, repeated, flagged and padded packets with a deterministic oracle."""
import argparse
import json
import subprocess
from pathlib import Path

import numpy as np

from compare import HERE, DEFAULT_PROJ, fixed_oracle

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--original",type=Path,default=DEFAULT_PROJ)
    args=parser.parse_args()
    out=HERE/"verify"/"edges"
    out.mkdir(parents=True,exist_ok=True)
    ref=out/"baseline_projection.v"
    ref.write_text((args.original/"rtl/projections.v").read_text().replace("module projections (","module baseline_projection (",1))
    exe=out/"edges.vvp"
    subprocess.run(["iverilog","-g2012","-s","edge_tb","-o",str(exe),str(HERE/"edge_tb.sv"),str(ref),
                    str(HERE/"rtl/projections.v"),str(HERE/"rtl/kv_q8_block.v")],check=True)
    rng=np.random.default_rng(20261207)
    dtype=np.dtype([("scale","<f2"),("lanes","i1",(32,))])
    reports=[]
    cases=[(n,0,-1) for n in (0,1,2,3,7,8,9,15)]+[(3,0,t) for t in (1,17,42,43,44,60,100,170)]+[(3,f,-1) for f in (1,2,3)]
    for i,(n,flags,abort) in enumerate(cases):
        x=np.zeros(20,dtype=dtype)
        w=np.zeros((n,20),dtype=dtype)
        x["lanes"]=rng.integers(-128,128,size=(20,32),dtype=np.int16)
        w["lanes"]=rng.integers(-128,128,size=(n,20,32),dtype=np.int16)
        x["scale"]=rng.choice([-(2**-22),2**-24,0.01,0,0.25],size=20)
        w["scale"]=rng.choice([-0.023,2**-20,2**-24,0.03125],size=(n,20))
        if flags & 1:
            x["scale"][0]=65504
            w["scale"][0,0]=65504
            x["lanes"][0,:]=127
            w["lanes"][0,0,:]=127
        if flags & 2:
            # Nonfinite scale on a zero-valued block isolates flag 1.
            w["scale"][0,1]=np.inf
            w["lanes"][0,1,:]=0
        payload=x.tobytes()+bytes.fromhex("aa55bb66cc77dd88")+w.tobytes()
        payload+=bytes([0xdf])*(-len(payload)%16)
        fixture=out/f"{i}.hex"; gold=out/f"{i}.gold"
        fixture.write_text("".join(payload[j:j+16][::-1].hex()+"\n" for j in range(0,len(payload),16)))
        if not flags:
            gold.write_text("".join(f"{int(v)&((1<<64)-1):016x}\n" for v in fixed_oracle(w,x)))
        command=["vvp",str(exe),f"+IN={fixture}",f"+GOLD={gold}",f"+ROWS={n}",f"+FLAGS={flags}",f"+ABORT={abort}"]
        result=subprocess.run(command,text=True,capture_output=True)
        log=result.stdout+result.stderr
        (out/f"{i}.log").write_text(log)
        if result.returncode!=0 or "PASS" not in log:
            raise RuntimeError(log)
        reports.append({"rows":n,"flags":flags,"reset_after_accepted_beats":abort,"complete_commands":2,"pass":True})
    (HERE/"verify/edge-results.json").write_text(json.dumps(reports,indent=2)+"\n")
    print(f"PASS {len(cases)} cases, {2*len(cases)} complete commands, eight mid-stream resets, nonzero padding, golden rows and cycle-for-cycle reference scoreboard.")
if __name__=="__main__":
    main()
