"""Bounded equivalence on every bit of a 17-beat sector, plus original control induction."""
import argparse
import subprocess
from pathlib import Path

from compare import DEFAULT_PROJ,HERE

def run(command,path,cwd):
    with path.open("w") as log:
        subprocess.run(command,cwd=cwd,stdout=log,stderr=subprocess.STDOUT,check=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--original",type=Path,default=DEFAULT_PROJ)
    args=parser.parse_args()
    original=args.original.resolve()
    out=HERE/"verify/formal"
    out.mkdir(parents=True,exist_ok=True)
    for name,file,expr in (("original",original/"rtl/projections.v","bytes[271:0]"),
                           ("candidate",HERE/"rtl/projections.v","block")):
        src=file.read_text().replace("module projections (",f"module {name} (\n    output wire formal_emit,output wire [271:0] formal_block,",1)
        src=src.replace("endmodule",f"assign formal_emit=emit;\nassign formal_block={expr};\nendmodule")
        (out/f"{name}.v").write_text(src)
    (out/"sector.sv").write_text("""module sector(input clk,input [127:0] data);
    reg [5:0] step=0;
    always @(posedge clk) step<=step+1;
    wire valid=step!=6 && step!=11 && step!=12;
    wire oe,ce,orr,cr;
    wire [271:0] ob,cb;
    original a(.clk(clk),.resetn(step!=0),.start(step==1),.rows(32'd3),.row_base(32'd0),
        .s_valid(valid),.s_ready(orr),.s_data(data),.formal_emit(oe),.formal_block(ob));
    candidate b(.clk(clk),.resetn(step!=0),.start(step==1),.rows(32'd3),.row_base(32'd0),
        .s_valid(valid),.s_ready(cr),.s_data(data),.formal_emit(ce),.formal_block(cb));
    reg [4:0] blocks=0;
    always @(posedge clk) if(step!=0) begin
        assert(orr==cr && oe==ce);
        if(oe) begin assert(ob==cb); blocks<=blocks+1; end
        if(step==24) assert(blocks>=8);
    end
endmodule
""")
    (out/"sector.ys").write_text(f"""read_verilog -sv -formal original.v candidate.v {HERE}/rtl/kv_q8_block.v sector.sv
prep -top sector -flatten
async2sync
chformal -lower
opt_clean -purge
opt
sat -verify -seq 26 -prove-asserts
""")
    run(["yosys","-Q","-s","sector.ys"],out/"sector.log",out)
    # Reuse the baseline public-interface control properties on the candidate.
    proven=(original/"induction.ys").read_text().replace("rtl/projections.v",str(HERE/"rtl/projections.v")).replace("rtl/kv_q8_block.v",str(HERE/"rtl/kv_q8_block.v")).replace("protocol.sv",str(original/"protocol.sv"))
    (out/"control.ys").write_text(proven)
    run(["yosys","-Q","-s","control.ys"],out/"control.log",out)
    assert "SUCCESS" in (out/"sector.log").read_text()
    assert "Induction step proven: SUCCESS!" in (out/"control.log").read_text()
    print("PASS arbitrary 128-bit data each cycle; 26-clock first-sector miter with three gaps, nonvacuous eight checked blocks. PASS original counter/reset/done/launch properties by temporal induction.")
if __name__=="__main__":
    main()
