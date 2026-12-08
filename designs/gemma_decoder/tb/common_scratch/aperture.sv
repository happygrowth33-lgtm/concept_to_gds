`default_nettype none
// Single admitted AXI target, 16-byte INCR bursts, one outstanding transaction.
// The interconnect selects this slave for the dynamic 64 KiB private prefix.
module common_scratch_aperture(
    input wire clk,resetn,input wire [31:0] base,
    input wire arvalid,output wire arready,input wire [31:0] araddr,input wire [7:0] arlen,
    input wire [2:0] arsize,input wire [1:0] arburst,
    output reg rvalid,input wire rready,output wire [127:0] rdata,output reg rlast,output reg [1:0] rresp,
    input wire awvalid,output wire awready,input wire [31:0] awaddr,input wire [7:0] awlen,
    input wire [2:0] awsize,input wire [1:0] awburst,
    input wire wvalid,output wire wready,input wire [127:0] wdata,input wire [15:0] wstrb,input wire wlast,
    output reg bvalid,input wire bready,output reg [1:0] bresp);
    localparam IDLE=0, READ_DATA=1, WRITE_DATA=2, WRITE_RESPONSE=3;
    reg [1:0] state;
    reg [11:0] word_addr;
    reg [8:0] left;
    reg bad;
    function automatic legal(input [31:0] a,input [7:0] n,input [2:0] sz,input [1:0] burst);
        reg [32:0] bytes;
        begin
            bytes=({25'b0,n}+1'b1)<<4;
            legal=sz==4 && burst==1 && n<16 && a[3:0]==0 && a>=base &&
                  ({1'b0,a}+bytes)<={1'b0,base}+33'd65536 &&
                  {1'b0,base}+33'd65536<=33'h100000000 && {21'b0,a[11:0]}+bytes<=4096;
        end
    endfunction
    assign arready=resetn && state==IDLE;
    assign awready=resetn && state==IDLE && !arvalid;
    assign wready=resetn && state==WRITE_DATA;
    wire read_word=state==READ_DATA && left!=0 && (!rvalid || rready);
    wire valid_write=wvalid && wready && !bad && (wlast==(left==1));
    (* ram_style="block" *) reg [127:0] memory[0:4095];
    reg [127:0] q;
    assign rdata=rresp==0?q:128'b0;
    always @(posedge clk) begin
        if(read_word && !bad) q<=memory[word_addr];
        for(integer i=0;i<16;i=i+1)
            if(valid_write && wstrb[i]) memory[word_addr][i*8+:8]<=wdata[i*8+:8];
    end
    always @(posedge clk) begin
        if(!resetn) begin state<=IDLE;rvalid<=0;bvalid<=0;left<=0;bad<=0;rlast<=0;rresp<=0;bresp<=0;end
        else case(state)
            IDLE: if(arvalid && arready) begin
                state<=READ_DATA;word_addr<=(araddr-base)>>4;left<={1'b0,arlen}+1'b1;
                bad<=!legal(araddr,arlen,arsize,arburst);
            end else if(awvalid && awready) begin
                state<=WRITE_DATA;word_addr<=(awaddr-base)>>4;left<={1'b0,awlen}+1'b1;
                bad<=!legal(awaddr,awlen,awsize,awburst);
            end
            READ_DATA: if(read_word) begin
                rvalid<=1;rlast<=left==1;rresp<=bad?2:0;
                word_addr<=word_addr+1'b1;left<=left-1'b1;
            end else if(rvalid && rready) begin rvalid<=0;state<=IDLE;end
            WRITE_DATA: if(wvalid && wready) begin
                if(left!=0) left<=left-1'b1;
                word_addr<=word_addr+1'b1;
                if(wlast!=(left==1)) bad<=1;
                if(wlast) begin
                    bvalid<=1;bresp<=bad || left!=1 ? 2:0;state<=WRITE_RESPONSE;
                end
            end
            WRITE_RESPONSE: if(bvalid && bready) begin bvalid<=0;state<=IDLE;end
        endcase
    end
endmodule
`default_nettype wire
