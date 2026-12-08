"""Build a four-command ROM for the original gemma_decoder scheduler RTL."""
import subprocess
import sys
from pathlib import Path

TB=Path(__file__).resolve().parent
out=Path(sys.argv[1])
fixtures=Path(sys.argv[2])
rows=int(sys.argv[3])
rom=out/"head_cut_test.sv"
s=rom.read_text()
head=s[:s.index("\n);")+3]
extra="""    input wire host_begin,host_token,host_result_ready,
    output wire host_result,host_is_begin,host_has_token,begin_mem_valid,observe_issue,observe_retire,
    output wire [1:0] host_status,output wire [7:0] observed_op,
    output wire [31:0] host_id,host_issued,host_retired,host_stale,observed_input,observed_output,
"""
wrapper=head.replace("    input wire clk,",extra+"    input wire clk,")+'\n'+(TB/"absolute_scheduler.svh").read_text()+"\nendmodule\n"
rom.write_text(s.replace("module head_cut_test(","module head_fabric(",1)+"\n"+wrapper)
arena=[106536960,223744,178257920,90112,108527616,4194304,16]
(out/"deck.vh").write_text("localparam [9:0] LAST_COMMAND=3,WARMUP_LAST=3;\nlocalparam [15:0] MAX_POSITION=16;\nlocalparam [31:0] PROFILE_ID=1;\n"+
                           "".join(f"localparam [31:0] ARENA_{i+1}_BYTES=32'd{n};\n" for i,n in enumerate(arena)))
cases={c[0]:[int(k) for k in c[1:]] for row in (fixtures/"cases.tsv").read_text().splitlines() if (c:=row.split())}
commands=[[1,0,0,0,0x50000000,0,0,0,0,0]]
for i,name in enumerate(["op16-blk.0.attn_q.weight","L10-decode-0"]):
    op,layer,width,n,src1,src2=cases[name]
    commands.append([op,layer,width,n,0x60003000+4096*i,0x10000000+src1,0x10000000+src2 if src2 else 0,
                     0x6000f000+0x3000*i,688+(3*1392640 if op==17 else width//32*34*n),4*n])
commands.append([14,0,640,rows,0x60005000,0x30000000,0,0x60015000,688+680*rows,4])
(out/"deck.hex").write_text("".join("".join(f"{v:08x}" for v in reversed(c))+"\n" for c in commands))
