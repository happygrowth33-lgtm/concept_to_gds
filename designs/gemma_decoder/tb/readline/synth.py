"""Synthesize the real scheduler, local mux and transport with four unchanged actors as black boxes."""
import argparse
import json
import re
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("designs", type=Path)
parser.add_argument("native", type=Path)
parser.add_argument("out", type=Path)
parser.add_argument("mode", choices=["original", "off", "on"])
a = parser.parse_args()
root, native, out = (p.resolve() for p in (a.designs, a.native, a.out))
out.mkdir()
rtl = root/"gemma_decoder/rtl"
endpoints = [rtl/"gemma_move_endpoint.sv", rtl/"gemma_vector_endpoint.sv",
             root/"gemma_format_endpoint/rtl/gemma_format_endpoint.sv",
             root/"gemma_attention_endpoint/rtl/gemma_attention_endpoint.sv"]
(out/"actors.v").write_text("".join(p.read_text().split("\n);", 1)[0] + "\n);\nendmodule\n" for p in endpoints))
top = "gemma_decoder_system"
param = "" if a.mode == "original" else f"chparam -set READ_LINES {int(a.mode=='on')} {top}"
script = f"""read_verilog -lib -sv {out}/actors.v
read_verilog -sv -I{native} {rtl}/gemma_decoder.v {root}/gemma_tensor_move/rtl/gemma_tensor_axi.sv {rtl}/gemma_decoder_system.sv
{param}
synth_xilinx -family xcup -flatten -noiopad -noclkbuf -top {top}
tee -o {out}/stat.json stat -json
"""
(out/"map.ys").write_text(script)
subprocess.run(["yosys", "-Q", "-q", "-l", str(out/"synth.log"), str(out/"map.ys")], cwd=native,check=True)
cells=json.loads((out/"stat.json").read_text())["modules"]["\\"+top]["num_cells_by_type"]
counts={name: sum(n for cell,n in cells.items() if re.fullmatch(pattern,cell)) for name,pattern in
        {"LUT":"LUT[1-6]", "FF":"FD.*", "RAMB18":"RAMB18.*", "RAMB36":"RAMB36.*", "DSP":"DSP.*"}.items()}
counts["cells"]=cells
(out/"summary.json").write_text(json.dumps(counts,indent=2)+"\n")
print(a.mode, {k:v for k,v in counts.items() if k!="cells"})
