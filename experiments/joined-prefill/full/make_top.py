#!/usr/bin/env python3
"""Expose real scheduler/endpoint transactions without changing the DUT."""

import sys
from pathlib import Path

source=Path(sys.argv[1]).read_text()
full="module gemma_decoder_kv260 " in source
name="gemma_decoder_kv260" if full else "gemma_decoder_system"
start=source.index(f"module {name} ")
header=source[start:source.index("\n);",start)]
header=header.replace(f"module {name} ","module observed_decoder ",1)
observe_commands=""
assign_commands=""
if full:
    groups={
        8:"cmd_op cmd_layer cmd_head",
        10:"cmd_index",
        1:"cmd_shared kv_commit first_published",
        16:"cmd_epoch cmd_position cmd_first_key cmd_visible_keys",
        18:"cmd_token_id",
        32:"cmd_second_src0 cmd_second_dst cmd_width cmd_rows cmd_src0 cmd_src1 cmd_src2 cmd_dst cmd_read_bytes cmd_write_bytes",
    }
    for width, leaves in groups.items():
        observe_commands+=f",\n    output wire [{width-1}:0] "+", ".join(leaves.split())
        assign_commands+="".join(f"    assign {leaf}=dut.{leaf};\n" for leaf in leaves.split())
    taps = {
        "local_route": (1,"local_route"),
        "local_request": (1,"mem_valid && dut.system.mem_ready"),
        "local_write": (1,"mem_write"),
        "local_address": (32,"mem_addr"),
        "local_wdata": (128,"mem_wdata"),
        "local_response": (1,"rsp_valid && dut.system.rsp_ready"),
        "local_error": (1,"rsp_error"),
        "local_rdata": (128,"rsp_data"),
    }
    for name_out,(width,signal) in taps.items():
        observe_commands+=f",\n    output wire [{width-1}:0] {name_out}"
        assign_commands+=f"    assign {name_out}=dut.system.{signal};\n"
extra=""",
    output wire observed_issue, observed_retire, observed_fault, observed_quiescent,
    output wire [15:0] observed_epoch, observed_position,
    output wire [9:0] observed_index,
    output wire [31:0] observed_read_bytes, observed_write_bytes{observe_commands}
);
    {name} #(.DECK_FILE(DECK_FILE)) dut(.*);
    assign observed_issue={scheduler}.cmd_valid && {scheduler}.cmd_ready;
    assign observed_retire={scheduler}.retire_valid && {scheduler}.retire_ready;
    assign observed_fault={scheduler}.retire_fault;
    assign observed_quiescent={scheduler}.retire_quiescent;
    assign observed_epoch={scheduler}.retire_epoch;
    assign observed_position={scheduler}.retire_position;
    assign observed_index={scheduler}.retire_index;
    assign observed_read_bytes={scheduler}.retire_read_bytes;
    assign observed_write_bytes={scheduler}.retire_write_bytes;
{assign_commands}
endmodule
""".format(name=name,observe_commands=observe_commands,assign_commands=assign_commands,
           scheduler="dut.system.scheduler" if full else "dut.scheduler")
Path(sys.argv[2]).write_text("`timescale 1ns/1ps\n"+header+extra)
