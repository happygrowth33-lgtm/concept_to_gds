"""Estimate logic after mapping the actual concurrent RTL to UltraScale+ primitives."""
import concurrent.futures
import json
import subprocess
from pathlib import Path

HERE=Path(__file__).resolve().parent

def map_lanes(lanes):
    raw=f"map-{lanes}.json"
    commands=[
        "read_verilog rtl/projections_parallel.v rtl/projections.v rtl/kv_q8_block.v",
        f"chparam -set LANES {lanes} projections_parallel",
        "synth_xilinx -family xcup -flatten -top projections_parallel -noiopad -noclkbuf",
        "check -assert",
        f"tee -o {raw} stat -json"]
    with (HERE/f"map-{lanes}.log").open("w") as f:
        subprocess.run(["yosys","-Q","-p","; ".join(commands)],cwd=HERE,
                       stdout=f,stderr=subprocess.STDOUT,check=True)
    data=json.loads((HERE/raw).read_text())["design"]["num_cells_by_type"]
    return {"ports":lanes,"DSP48E2":data.get("DSP48E2",0),
            "flip_flops":sum(v for k,v in data.items() if k.startswith("FD")),
            "LUT1_to_LUT6":sum(data.get(f"LUT{k}",0) for k in range(1,7)),
            "RAMB36E2":data.get("RAMB36E2",0),"RAMB18E2":data.get("RAMB18E2",0),
            "URAM288":data.get("URAM288",0),"cells":data}

if __name__=="__main__":
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        result=list(pool.map(map_lanes,(1,2,4)))
    (HERE/"mapped.json").write_text(json.dumps(result,indent=2)+"\n")
    for r in result: print({k:v for k,v in r.items() if k!="cells"})
