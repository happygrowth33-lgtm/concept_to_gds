#!/usr/bin/env python3
"""Create a fresh, standalone two-clock Vivado 2022.2 stage from frozen scalar img03."""
import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
FROZEN="2fe058cf996587e5dedb6f059fa1a9baf79c22433a06452720376e83d0150dac"

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def change(path, before, after):
    text=path.read_text()
    if text.count(before)!=1:
        raise ValueError(f"Frozen anchor changed in {path.name}: {before}")
    path.write_text(text.replace(before,after))

R2_FROZEN="fe6a0f2a79b85710e3728991f59559d8b5ffe4cd45758f0b4960758782eee2ae"

def stage(src, out, mhz, *, r2=False):
    base_manifest=R2_FROZEN if r2 else FROZEN
    for row in (HERE/"candidate-source.sha256").read_text().splitlines():
        expected,name=row.split(maxsplit=1)
        if digest(HERE/name)!=expected:
            raise ValueError("Candidate source changed: "+name)
    if digest(src/"SHA256SUMS")!=base_manifest:
        raise ValueError("Wrong scalar img03 manifest")
    for row in (src/"SHA256SUMS").read_text().splitlines():
        h,name=row.split(maxsplit=1)
        if digest(src/name)!=h:
            raise ValueError("Frozen input changed: "+name)
    if out.exists(): raise FileExistsError(out)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        dst=Path(tmp)/"stage";dst.mkdir()
        for name in ("rtl","include","memory"):
            shutil.copytree(src/name,dst/name)
        for name in ("build.sh","build.tcl","bd.tcl","ports.tcl","verify_wrapper.py","board-ports.json",
                     "board-ports.txt","package.sh","resident.dts","deck.json"):
            shutil.copy2(src/name,dst/name)
        shutil.copy2(HERE.parent/"rtl/gemma_decoder_kv260.sv",dst/"rtl/003_gemma_decoder_kv260.sv")
        for name in ("gemma_dual_reset.sv","gemma_head_cdc_bridge.v","gemma_clocked_resident_head.sv","gemma_clock_fifo.sv","gemma_hp_lane_cdc.sv"):
            shutil.copy2(HERE/name,dst/"rtl"/name)
        for name in ("dual_head_hp.svh","bridge_props.vh"):
            shutil.copy2(HERE/name,dst/"include"/name)
        for name in ("cdc_constraints.tcl","bd_clock_checks.tcl"):
            shutil.copy2(HERE/name,dst/name)
        bd=dst/"bd.tcl";rtl=dst/"rtl/gemma_resident_top.v";build=dst/"build.tcl"
        change(rtl,"wire clk, resetn;","wire clk, resetn, head_clk, head_resetn;")
        change(rtl,".decoder_clk(clk),",".decoder_clk(clk), .head_clk(head_clk), .head_resetn(head_resetn),")
        change(rtl,".clk(clk),",".clk(clk), .head_clk(head_clk), .head_resetn(head_resetn),")
        ports=json.loads((dst/"board-ports.json").read_text())
        for name in ("head_clk","head_resetn"):
            ports[name]=["output",1]
            with (dst/"board-ports.txt").open("a") as f:f.write(f"{name} output 1\n")
        (dst/"board-ports.json").write_text(json.dumps(ports,indent=2)+"\n")
        change(bd,"CONFIG.ASSOCIATED_BUSIF csr:hp0:hp1:hp2:hp3","CONFIG.ASSOCIATED_BUSIF csr")
        change(bd,"create_bd_cell -type ip -vlnv xilinx.com:ip:clk_wiz:6.0 fabric_clock",
               """set head_clk_port [create_bd_port -dir O -type clk head_clk]
set_property -dict {CONFIG.ASSOCIATED_BUSIF hp0:hp1:hp2:hp3 CONFIG.ASSOCIATED_RESET head_resetn} $head_clk_port
set head_rst_port [create_bd_port -dir O -type rst head_resetn]
set_property CONFIG.POLARITY ACTIVE_LOW $head_rst_port
create_bd_cell -type ip -vlnv xilinx.com:ip:clk_wiz:6.0 fabric_clock""")
        change(bd,"CONFIG.CLKOUT1_REQUESTED_OUT_FREQ [expr {1.25*$input_mhz}]]",
               f"CONFIG.NUM_OUT_CLKS 2 CONFIG.CLKOUT2_USED true CONFIG.CLKOUT2_REQUESTED_OUT_FREQ {mhz} CONFIG.CLKOUT1_REQUESTED_OUT_FREQ [expr {{1.25*$input_mhz}}]]")
        change(bd,"proc bridge {name source sink clock}", """set head_clk [get_bd_pins fabric_clock/clk_out2]
create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 head_rst
set_property CONFIG.C_EXT_RESET_HIGH 0 [get_bd_cells head_rst]
connect_bd_net $head_clk [get_bd_pins head_rst/slowest_sync_clk] $head_clk_port
connect_bd_net [get_bd_pins ps/pl_resetn0] [get_bd_pins head_rst/ext_reset_in]
connect_bd_net [get_bd_pins fabric_clock/locked] [get_bd_pins head_rst/dcm_locked]
connect_bd_net [get_bd_pins head_rst/peripheral_aresetn] $head_rst_port

proc bridge {name source sink clock {reset_cell rst}}""")
        change(bd,"[get_bd_pins rst/interconnect_aresetn]","[get_bd_pins ${reset_cell}/interconnect_aresetn]")
        change(bd,"bridge dma$lane $port $target $data_clk","bridge dma$lane $port $target $head_clk head_rst")
        change(bd,"connect_bd_net $data_clk [get_bd_pins ps/saxihp","connect_bd_net $head_clk [get_bd_pins ps/saxihp")
        change(bd,"decoder_clk fabric_clock/clk_out1}", "decoder_clk fabric_clock/clk_out1 head_clk fabric_clock/clk_out2 head_resetn head_rst/peripheral_aresetn}")
        change(bd,"save_bd_design","source [file join $stage bd_clock_checks.tcl]\nsave_bd_design")
        change(bd,'$driver ne "/$source"','[llength $driver]!=1 || [get_property PATH $driver] ne "/$source"')
        change(bd,'[file tail $mapped]','[get_property NAME $mapped]')
        hz=round(float(mhz)*1_000_000)
        change(bd,"require_hz $port 125000000",f"require_hz $port {hz}")
        change(bd,"[get_bd_intf_pins ps/S_AXI_HP${lane}_FPD] 125000000",f"[get_bd_intf_pins ps/S_AXI_HP${{lane}}_FPD] {hz}")
        change(build,"GQA_FOLDED_EXP GQA_OUTPUT_LOOKAHEAD","GQA_FOLDED_EXP GQA_OUTPUT_LOOKAHEAD GEMMA_DUAL_HEAD")
        change(build,"write_checkpoint synthesized.dcp","source [file join $stage cdc_constraints.tcl]\nwrite_checkpoint synthesized.dcp")
        change(build,"report_clock_interaction -file clock-interaction.rpt",
               "report_clock_interaction -file clock-interaction.rpt\nreport_cdc -details -file cdc.rpt\nreport_bus_skew -file bus-skew.rpt\nreport_exceptions -file exceptions.rpt\nheadcdc::verify")
        change(build,"foreach delay {max min} {",f'''set hclock [get_clocks -quiet -of_objects [get_pins -of_objects $mmcm -filter {{REF_PIN_NAME == CLKOUT1}}]]
if {{[llength $hclock]!=1 || abs([get_property PERIOD $hclock]-{1000/float(mhz):.6f})>0.02}} {{error "Missing routed head clock"}}
foreach delay {{max min}} {{
    set hp [get_timing_paths -from $hclock -to $hclock -delay_type $delay -max_paths 1]
    if {{[llength $hp]!=1 || [get_property SLACK $hp]<=0}} {{error "Head $delay timing failed"}}
    puts "CLOSED head $delay [get_property SLACK $hp] ns"''')
        change(dst/"build.sh","'CLOSED global min';","'CLOSED global min' 'CLOSED head max' 'CLOSED head min' 'HEAD_CDC constraints applied' 'HEAD_CDC routed connectivity' 'HEAD_BD post-validation';")
        (dst/"source-manifest.json").write_text(json.dumps({
            "scalar_rtl":"692b0fa99a6774530a119c5d3be207e87f4090b2","base_stage_sha256":base_manifest,
            "system_target_mhz":125,"head_target_mhz":float(mhz),"physical_qualification":"unmeasured",
            "controller_queue":"unstaged","rtl_input_sha256":{p.name:digest(p) for p in sorted((dst/"rtl").iterdir())}
        },indent=2)+"\n")
        sums="".join(f"{digest(p)}  {p.relative_to(dst)}\n" for p in sorted(dst.rglob("*")) if p.is_file())
        (dst/"SHA256SUMS").write_text(sums)
        dst.rename(out)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("scalar_stage",type=Path);p.add_argument("new_stage",type=Path)
    p.add_argument("head_mhz",choices=["166.667","200"])
    args=p.parse_args();stage(args.scalar_stage.resolve(),args.new_stage.resolve(),args.head_mhz)
