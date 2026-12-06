"""Simulate independently fed synchronous instances; subsequent output checks use exact per-block oracles."""
import concurrent.futures
import json
import re
import subprocess
from pathlib import Path

import numpy as np

from run import BASE, GENERATED, HERE, Q8, fixed_oracle, sha

def compile_top(lanes):
    build=HERE / f"obj{lanes}"
    cmd=["verilator","--binary","--timing","-Wno-fatal","--top-module","parallel_tb",
         f"-GLANES={lanes}","--Mdir",str(build),"parallel_tb.sv",
         "rtl/projections_parallel.v","rtl/projections.v","rtl/kv_q8_block.v"]
    with (HERE/f"compile-{lanes}.log").open("w") as stream:
        subprocess.run(cmd,cwd=HERE,stdout=stream,stderr=subprocess.STDOUT,check=True)
    return build/"Vparallel_tb"

def simulate(item):
    case, lanes, stall, exe = item
    prefix=GENERATED/f"{case}-{lanes}p-{stall}s"
    # Each .hex line is the little-endian payload represented as one 128-bit word.
    data=b"".join(bytes.fromhex(s)[::-1] for s in (GENERATED/f"{case}.hex").read_text().splitlines())
    x=np.frombuffer(data[:680],dtype=Q8)
    weights=np.frombuffer(data[688:],dtype=Q8).reshape(-1,20)
    rows=len(weights)
    assert rows%lanes==0
    shard=rows//lanes
    expected=fixed_oracle(weights,x)
    input_bytes=0
    for i,part in enumerate(np.split(weights,lanes)):
        payload=data[:688]+part.tobytes()
        payload+=bytes(-len(payload)%16)
        input_bytes+=len(payload)
        with Path(f"{prefix}.{i}.hex").open("w") as f:
            f.writelines(payload[j:j+16][::-1].hex()+"\n" for j in range(0,len(payload),16))
    cmd=[str(exe),f"+SHARD={shard}",f"+STALL={stall}",f"+PREFIX={prefix}"]
    log=subprocess.check_output(cmd,cwd=HERE,text=True,stderr=subprocess.STDOUT)
    Path(f"{prefix}.log").write_text(log)
    summary=re.search(r"PASS lanes=(\d+) cycles=(\d+) peak_concurrent_results=(\d+)", log)
    assert summary and int(summary[1])==lanes
    group_cycles=int(summary[2])
    per_lane=[]
    all_values=[]
    for i in range(lanes):
        rec=[tuple(map(int,s.split(","))) for s in Path(f"{prefix}.{i}.csv").read_text().splitlines()]
        values=np.array([r[1] for r in rec],dtype=np.int64)
        assert [r[0] for r in rec]==list(range(BASE+shard*i,BASE+shard*(i+1)))
        assert np.array_equal(values,expected[shard*i:shard*(i+1)])
        all_values.extend(values)
        stats=re.search(rf"lane={i} rows=(\d+) beats=(\d+) first=(\d+) last=(\d+)",log)
        assert stats and int(stats[1])==shard and int(stats[3])==rec[0][2] and int(stats[4])==rec[-1][2]
        per_lane.append({"row_start":shard*i,"row_count":shard,"beats":int(stats[2]),
                         "first_output_cycle":int(stats[3]),"last_output_cycle":int(stats[4])})
    assert sum(l["beats"]*16 for l in per_lane)==input_bytes
    assert group_cycles==1+max(l["last_output_cycle"] for l in per_lane)
    result={"group":case,"rows":rows,"ports":lanes,"stall":bool(stall),"cycles":group_cycles,
            "input_bytes":input_bytes,"dense_output_bytes":rows*8,"weight_bytes":weights.nbytes,
            "peak_concurrent_result_commits":int(summary[3]),"per_port":per_lane,
            "fixed_mismatches":0,"global_fixed_output_sha256":sha(np.array(all_values,dtype="<i8").tobytes())}
    print(case,lanes,stall,group_cycles,input_bytes,flush=True)
    return result

def main():
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        binaries=dict(zip((1,2,4),pool.map(compile_top,(1,2,4))))
        cases=[(name,n,s,binaries[n]) for s in (0,1) for name in ("ffn","qkv") for n in (1,2,4)]
        results=list(pool.map(simulate,cases))
    for rec in results:
        baseline=next(r for r in results if r["group"]==rec["group"] and r["ports"]==1 and r["stall"]==rec["stall"])
        rec["speedup_over_1port_same_stall_mode"]=baseline["cycles"]/rec["cycles"]
        assert rec["global_fixed_output_sha256"]==baseline["global_fixed_output_sha256"]
    (HERE/"parallel-results.json").write_text(json.dumps(results,indent=2)+"\n")

if __name__=="__main__":
    main()
