"""Map both exact four-engine top levels using identical XCUP settings."""
import argparse
import concurrent.futures
import json
import subprocess
from pathlib import Path

HERE=Path(__file__).resolve().parent

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--original",type=Path,default=HERE.parents[1]/"offline-matrix/projections/rtl")
    args=parser.parse_args()
    def map_one(item):
        name,src=item
        src=src.resolve()
        out=HERE/"verify"/f"map-{name}.json"
        script="\n".join(["read_verilog projections_parallel.v projections.v kv_q8_block.v",
            "chparam -set LANES 4 projections_parallel",
            "synth_xilinx -family xcup -flatten -top projections_parallel -noiopad -noclkbuf",
            "check -assert",f'tee -o "{out}" stat -json'])
        ys=out.with_suffix(".ys")
        ys.write_text(script+"\n")
        with out.with_suffix(".log").open("w") as log:
            subprocess.run(["yosys","-Q","-s",str(ys)],cwd=src,stdout=log,stderr=subprocess.STDOUT,check=True)
        cell=json.loads(out.read_text())["design"]["num_cells_by_type"]
        return {"implementation":name,"DSP48E2":cell.get("DSP48E2",0),"FF":sum(v for k,v in cell.items() if k.startswith("FD")),
                "LUT1_to_6":sum(cell.get(f"LUT{i}",0) for i in range(1,7)),"RAMB18E2":cell.get("RAMB18E2",0),
                "RAMB36E2":cell.get("RAMB36E2",0),"cells":cell}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        result=list(pool.map(map_one,(("baseline",args.original),("candidate",HERE/"rtl"))))
    (HERE/"verify/mapped.json").write_text(json.dumps(result,indent=2)+"\n")
    for v in result: print({k:x for k,x in v.items() if k!="cells"})
if __name__=="__main__":
    main()
