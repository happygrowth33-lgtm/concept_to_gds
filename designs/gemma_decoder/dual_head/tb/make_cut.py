"""Build a bounded fixture around the production head instance and HP mux."""
import sys
from pathlib import Path
rtl=Path(__file__).resolve().parents[2]/"rtl/gemma_decoder_kv260.sv"
if len(sys.argv)>3:
    rtl=Path(sys.argv[3])
s=rtl.read_text()
hp=s[s.index("    output wire [127:0] m_axi_araddr"):s.index("\n);")]
pins=s[s.index("    wire [31:0] local_araddr;"):s.index("    gemma_decoder_system #")]
head=s[s.index(" `ifdef GEMMA_DUAL_HEAD\n    wire head_owner;"):s.index("endmodule")]
# Bound only vocabulary size. No other alteration to the instantiated production path.
rows=int(sys.argv[2]) if len(sys.argv)>2 else 8
if rows<8 or rows>262144 or rows%8:
    raise ValueError("VOCAB_ROWS must be 8..262144 in groups of eight")
for name in ("gemma_resident_head","gemma_clocked_resident_head"):
    head=head.replace(name+" head(",name+f" #(.VOCAB_ROWS({rows})) head(")
text="""`timescale 1ns/1ps
module head_cut_test(
    input wire clk,resetn,head_clk,head_resetn,cmd_valid,retire_ready,
    input wire [7:0] cmd_op, input wire [9:0] cmd_index,input wire [15:0] cmd_epoch,cmd_position,
    input wire [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_src2,cmd_dst,
    output wire cmd_ready,retire_valid,retire_fault,
    output wire [9:0] retire_index,output wire [15:0] retire_epoch,retire_position,
    output wire [17:0] retire_token,output wire [31:0] retire_reads,retire_writes,
    input wire use_legacy,ss_arv,ss_awv,ss_wv,ss_rr,ss_br,ss_wlast,
    input wire [31:0] ss_araddr,ss_awaddr,input wire [7:0] ss_arlen,ss_awlen,
    input wire [127:0] ss_wdata,input wire [15:0] ss_wstrb,
    output wire ss_arr,ss_awr,ss_wr,ss_rv,ss_bv,ss_rlast,
    output wire [127:0] ss_rdata,output wire [1:0] ss_rresp,ss_bresp,
"""+hp+"""
);
`ifdef GEMMA_DUAL_HEAD
    wire sys_run,head_run;
    gemma_dual_reset reset_fence(.*);
`endif
    wire selected_head=cmd_op==14 || cmd_op==16 || cmd_op==17;
    wire selected_projection=cmd_op==6;
    wire external_retire_ready=retire_ready;
    wire head_ready,head_retire,head_fault;
    wire [9:0] head_index;wire [15:0] head_epoch,head_position;
    wire [31:0] head_read_bytes,head_write_bytes;wire [17:0] head_token;
    assign {cmd_ready,retire_valid,retire_fault,retire_index,retire_epoch,retire_position,retire_token,retire_reads,retire_writes}=
           {head_ready,head_retire,head_fault,head_index,head_epoch,head_position,head_token,head_read_bytes,head_write_bytes};
"""+pins
out={"arr":"arready","awr":"awready","wr":"wready","rv":"rvalid","bv":"bvalid",
     "rlast":"rlast","rdata":"rdata","rresp":"rresp","bresp":"bresp"}
for short,name in out.items():
    text+=f"    assign ss_{short}=use_legacy?projection_{name}:local_{name};\n"
for group,valid in (("local","!use_legacy"),("projection","use_legacy")):
    for name,short in (("arvalid","arv"),("awvalid","awv"),("wvalid","wv"),("rready","rr"),("bready","br")):
        text+=f"    assign {group}_{name}=({valid}) && ss_{short};\n"
    for name in ("araddr","arlen","awaddr","awlen","wdata","wstrb","wlast"):
        text+=f"    assign {group}_{name}=ss_{name};\n"
    for ch in ("ar","aw"):
        text+=f"    assign {group}_{ch}size=4;assign {group}_{ch}burst=1;\n"
Path(sys.argv[1]).write_text(text+head+"endmodule\n")
