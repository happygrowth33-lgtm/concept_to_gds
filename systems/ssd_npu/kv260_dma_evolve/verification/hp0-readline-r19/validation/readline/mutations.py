"""Check that directed tests kill the specific stale-data, safety and response bugs."""
import argparse
import json
import subprocess
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument("out", type=Path)
p.add_argument("native", type=Path)
a=p.parse_args()
out,native=a.out.resolve(),a.native.resolve()
out.mkdir()
here=Path(__file__).resolve().parent
root=here.parents[2]
transport=root/"gemma_tensor_move/rtl/gemma_tensor_axi.sv"
scheduler=root/"gemma_decoder/rtl/gemma_decoder.v"
mutations=[
    ("foreign_flush", transport, "if (line_flush) begin", "if (1'b0) begin"),
    ("local_alias", transport, "if (same0) valid[0]<=0;", "if (1'b0) valid[0]<=0;"),
    ("prefetch_error", transport, "if (m_axi_rresp!=0) fill_bad<=1;", "if (m_axi_rresp!=0) begin fill_bad<=1; rsp_error<=1; end"),
    ("bad_fill_published", transport, "!cancelled && !line_flush", "1'b1"),
    ("short_last", transport, "if (!good_frame || late_last) rsp_error<=1;", "if (late_last) rsp_error<=1;"),
    ("lower_edge", scheduler, "{line_probe_addr[31:8],8'h00} >= arena_base[region]", "line_probe_addr >= arena_base[region]"),
    ("upper_edge", scheduler, "{line_probe_addr[31:8],8'hff} < arena_end[region]", "line_probe_addr < arena_end[region]"),
]
receipt={}
for name,module,old,new in mutations:
    source = module.read_text()
    if source.count(old)!=1:
        raise ValueError("Drifted mutation target "+name)
    mutant=out/(name+".sv")
    mutant.write_text(source.replace(old,new))
    top="ranges_tb" if module==scheduler else "transport_tb"
    binary=out/(name+".vvp")
    subprocess.run(["iverilog","-g2012","-I",str(native),"-s",top,"-o",str(binary),str(mutant),str(here/(top+".sv"))],check=True)
    test=subprocess.run(["vvp",str(binary)],cwd=native,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    if not test.returncode or "FATAL:" not in test.stdout:
        raise ValueError("Mutation survived or harness failed: "+name)
    receipt[name]=test.stdout.splitlines()[0]
(out/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
print(json.dumps(receipt,indent=2))
