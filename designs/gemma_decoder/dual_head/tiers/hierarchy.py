#!/usr/bin/env python3
"""Elaborate the complete production top and audit the physical head's reachable module instances."""
import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
FLAGS = ("GQA_FOLDED_EXP", "GQA_OUTPUT_LOOKAHEAD", "GEMMA_DUAL_HEAD")


def head_instances(compiled):
    scopes = {}
    modules = {}
    current = ""
    clocks, parameters, definitions = {}, {}, {}
    files = []
    clock = re.compile(r'^\S+ \.net "(clk|head_clk)", 0 0, ([^;]+);')
    param = re.compile(r'^\S+ \.param/l "(VOCAB_ROWS|BODY_PORTS|READ_LINES)" .*?C4<([01]+)>;')
    scope = re.compile(r'^([A-Za-z0-9_]+) \.scope (\w+), "([^"]+)" "([^"]+)" (.*);$')
    with compiled.open() as assembly:
        for line in assembly:
            if line.startswith(":file_names "):
                files = [Path(row.strip().strip('";')).name for row in assembly]
                break
            if current:
                net = clock.match(line)
                value = param.match(line)
                if net:
                    clocks[current,net[1]] = net[2]
                if value:
                    parameters[current,value[1]] = int(value[2],2)
            m = scope.match(line.rstrip())
            if not m:
                continue
            key, kind, name, module, fields = m.groups()
            parent = fields.rsplit(", ", 1)[-1]
            path = scopes[parent] + "." + name if parent in scopes else name
            scopes[key] = path
            current = path
            if kind == "module":
                modules[path] = module
                location = fields.split(", ")
                definition = location[1] if len(location)>2 else location[0]
                definitions[path] = int(definition.split()[0])
    root = "gemma_resident_top.decoder.head"
    expected = {
        "gemma_resident_top": "gemma_resident_top",
        "gemma_resident_top.decoder": "gemma_decoder_kv260",
        root: "gemma_clocked_resident_head",
        root+".execution": "gemma_resident_head",
        root+".execution.pairs": "gemma_ffn_pairs",
        root+".execution.pairs.bridge": "gemma_ffn_fp32_bridge",
    }
    for port in range(4):
        lane = f"{root}.execution.port[{port}].lane"
        expected.update({lane:"gemma_head_lane",lane+".dot":"gemma_q8_exact",lane+".unpack":"pfl_fused_input"})
    for path, cell in expected.items():
        if modules.get(path) != cell:
            raise ValueError(f"{path} expected {cell}, found {modules.get(path)}")
    src = {"gemma_resident_head":"054_gemma_resident_head.sv", "gemma_q8_exact":"049_gemma_q8_exact.sv",
           "pfl_fused_input":"045_pfl_fused_input.v", "gemma_ffn_fp32_bridge":"047_gemma_ffn_bridge.sv"}
    system = clocks["gemma_resident_top","clk"]
    fast = clocks["gemma_resident_top","head_clk"]
    if system == fast:
        raise ValueError("Merged head/system clocks")
    for path, cell in expected.items():
        if cell in src and files[definitions[path]] != src[cell]:
            raise ValueError(f"Wrong physical source for {path}")
        expected_clock = fast if path.startswith(root+".execution") else system
        if clocks[path,"clk"] != expected_clock:
            raise ValueError(f"Wrong leaf clock for {path}")
    for path in ("gemma_resident_top.decoder",root):
        if clocks[path,"head_clk"] != fast:
            raise ValueError(f"Wrong head clock for {path}")
    if parameters["gemma_resident_top.decoder","READ_LINES"] != 1:
        raise ValueError("Missing production read lines")
    for path in (root,root+".execution"):
        if (parameters[path,"BODY_PORTS"],parameters[path,"VOCAB_ROWS"]) != (4,262144):
            raise ValueError("Wrong production head configuration")
    return expected


def elaborate(stage, out):
    os.setpriority(os.PRIO_PROCESS, 0, 20)
    out.mkdir()
    for line in (stage/"SHA256SUMS").read_text().splitlines():
        expected, name = line.split(maxsplit=1)
        if hashlib.sha256((stage/name).read_bytes()).hexdigest() != expected:
            raise ValueError(name)
    # Project's Tcl uses the staged *.v and *.sv, the include directory and exactly these three defines.
    tcl = (stage/"build.tcl").read_text()
    for anchor in ("set rtl [lsort [concat [glob $stage/rtl/*.sv] [glob $stage/rtl/*.v]]]",
                   "add_files -norecurse $rtl", "set_property include_dirs [list $stage/include] [current_fileset]",
                   "set_property verilog_define {" + " ".join(FLAGS) + "} [current_fileset]",
                   "synth_design -top gemma_resident_top -part $part"):
        if tcl.count(anchor) != 1:
            raise ValueError("Unexpected production fileset: " + anchor)
    rtl = sorted(p for p in (stage/"rtl").iterdir() if p.suffix in (".v",".sv"))
    ports = json.loads((stage/"board-ports.json").read_text())
    stub = out/"ps_fixture.v"
    stub.write_text("module gemma_resident_wrapper(\n" + ",\n".join(
        f"    {io} wire [{width-1}:0] {name}" for name,(io,width) in ports.items()) + "\n);\nendmodule\n")
    subprocess.run(["tclsh", stage/"ports.tcl", stub, stage/"board-ports.txt"], check=True)
    compiled = out/"top.vvp"
    with (out/"elaborate.log").open("w") as log:
        subprocess.run(["iverilog", "-g2012", "-s", "gemma_resident_top", "-t", "vvp",
                        "-I", stage/"include", *["-D"+flag for flag in FLAGS], "-o", compiled, *rtl, stub],
                       stdout=log, stderr=subprocess.STDOUT, cwd=out, check=True)
    instances = head_instances(compiled)
    result = {"stage_sha256":hashlib.sha256((stage/"SHA256SUMS").read_bytes()).hexdigest(),
              "active_fileset_rtl":len(rtl), "head_configuration":{"VOCAB_ROWS":262144,"BODY_PORTS":4,"READ_LINES":1},
              "elaborated_head_and_system_clock_nets":"distinct, selected execution leaves share physical head_clk", "ps_fixture_ports":len(ports), "checked_hierarchy":instances}
    (out/"result.json").write_text(json.dumps(result, indent=2) + "\n")
    print("PASS physical top, four head lanes, paired bridge", result["stage_sha256"], flush=True)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage",type=Path);p.add_argument("out",type=Path)
    args=p.parse_args()
    elaborate(args.stage.resolve(),args.out.resolve())
