`timescale 1ns/1ps
module protocol_tb;
    reg clk=0,resetn=0;
    always #4 clk=~clk;
    // Production BEGIN permits 16-byte alignment. Use a deliberately non-page-aligned base.
    reg [31:0] base=32'h23000110,araddr=0,awaddr=0;
    reg [7:0] arlen=0,awlen=0;
    reg [2:0] arsize=4,awsize=4;
    reg [1:0] arburst=1,awburst=1;
    reg arvalid=0,rready=0,awvalid=0,wvalid=0,wlast=0,bready=0;
    reg [127:0] wdata=0;
    reg [15:0] wstrb=0;
    wire arready,rvalid,rlast,awready,wready,bvalid;
    wire [1:0] rresp,bresp;
    wire [127:0] rdata;
    common_scratch_aperture dut(.*);
    task automatic put(input [31:0] a,input [7:0] n,input [127:0] data,input [15:0] mask,input [1:0] expect_b);
        @(negedge clk);wvalid=1;wdata=data;wstrb=mask;wlast=n==0;
        repeat(2) begin @(posedge clk); if(wready || bvalid) $fatal(1,"W/B before AW"); end
        @(negedge clk);awaddr=a;awlen=n;awvalid=1;
        do @(posedge clk);while(!awready);
        @(negedge clk);awvalid=0;
        for(int i=0;i<=n;i++) begin
            wdata=data+i;wlast=i==n;
            do begin @(posedge clk);if(bvalid) $fatal(1,"early B"); end while(!wready);
            @(negedge clk);
        end
        wvalid=0;
        repeat(3) begin @(posedge clk);if(!bvalid || bresp!==expect_b || arready || awready) $fatal(1,"B stall");end
        @(negedge clk);bready=1;@(posedge clk);@(negedge clk);bready=0;
    endtask
    task automatic get(input [31:0] a,input [7:0] n,input [127:0] data,input [1:0] expect_r);
        @(negedge clk);araddr=a;arlen=n;arvalid=1;
        do @(posedge clk);while(!arready);
        @(negedge clk);arvalid=0;
        for(int i=0;i<=n;i++) begin
            do @(posedge clk);while(!rvalid);
            repeat(3) begin
                @(posedge clk);
                if(!rvalid || rresp!==expect_r || rlast!==(i==n) ||
                   rdata!==(expect_r==0 ? data+i : 128'b0)) $fatal(1,"read %h beat %0d",a,i);
            end
            @(negedge clk);rready=1;@(posedge clk);@(negedge clk);rready=0;
        end
    endtask
    initial begin
        repeat(3) @(negedge clk);resetn=1;
        put(base,3,128'h1abc01,16'hffff,0);get(base,3,128'h1abc01,0);
        put(base,0,{16{8'hcc}},16'h0005,0);get(base,0,128'hcc_bccc,0);
        put(base+65520,0,128'hf00d,16'hffff,0);get(base+65520,0,128'hf00d,0);
        put(base+65520,1,0,16'hffff,2);get(base+65520,0,128'hf00d,0);
        get(base+65520,1,0,2);get(base-16,0,0,2);
        put(32'h23000ff0,1,0,16'hffff,2);get(32'h23000ff0,1,0,2);
        get(base+1,0,0,2);arsize=3;get(base,0,0,2);arsize=4;
        arburst=0;get(base,0,0,2);arburst=1;get(base,16,0,2);
        get(base,0,128'hcc_bccc,0);
        $display("PASS target 4-beat burst, partial strobe, backpressure, W before AW, non-page base, prefix/4KiB/alignment/shape errors");
        $finish;
    end
    initial begin #100000; $fatal(1,"timeout"); end
endmodule
