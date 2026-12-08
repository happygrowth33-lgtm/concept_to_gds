// Private bounded microbenchmark. Single-head mode is direct wiring to the native head.
// Paired mode accepts two legal 2048x640 op16 commands with common matrix addresses,
// a 688-byte activation per head, disjoint destinations, and an OKAY-response fabric.
module op16_pair (
    input wire clk,resetn,cmd_valid,pair_mode,input wire [15:0] position,
    input wire [31:0] act0,act1,weight,dst0,dst1,
    output wire cmd_ready,retire_valid,input wire retire_ready,output wire [1:0] fault,
    output wire [63:0] logical_read,logical_write,
    output wire [127:0] araddr, output wire [31:0] arlen, output wire [3:0] arvalid,
    input wire [3:0] arready, input wire [511:0] rdata,input wire [3:0] rlast,rvalid,output wire [3:0] rready,
    output wire [31:0] awaddr,output wire [7:0] awlen,output wire awvalid,input wire awready,
    output wire [127:0] wdata, output wire [15:0] wstrb, output wire wvalid,wlast, input wire wready,
    input wire bvalid,output wire bready,output wire [1:0] read_phase,output wire agreement_error
);
    wire [1:0] busy_ready, retired;
    wire [3:0] av[2],rr[2],ar_hand[2],r_hand[2];
    wire [127:0] addr[2]; wire [31:0] len[2];
    wire [1:0] avw,wv,wl,br;
    wire [31:0] wa[2]; wire [7:0] wlen[2]; wire [127:0] wd[2];wire [15:0] strobe[2];
    reg [1:0] phase; reg [5:0] act_beats;
    assign read_phase=phase;
    assign cmd_ready=busy_ready[0] && (!pair_mode || busy_ready[1]);
    assign retire_valid=retired[0] && (!pair_mode || retired[1]);
    wire fired_cmd=cmd_ready && cmd_valid;
    always @(posedge clk) begin
        if(!resetn || fired_cmd) begin phase<=0;act_beats<=0;end
        else if(pair_mode && phase!=2 && rvalid[0] && rready[0]) begin
            if(act_beats==42) begin act_beats<=0;phase<=phase+1'b1; end
            else act_beats<=act_beats+1'b1;
        end
    end
    wire shared=pair_mode && phase==2;
    wire read_b=pair_mode && phase==1;
    wire write_b=pair_mode && retired[0];
    wire [3:0] mismatch;
    for(genvar p=0;p<4;p=p+1)begin: hp
        assign mismatch[p]=shared && av[0][p] && av[1][p] &&
            ((addr[0][32*p+:32]!=addr[1][32*p+:32]) || (len[0][8*p+:8]!=len[1][8*p+:8]));
        wire match_both=av[0][p] && av[1][p] && !mismatch[p];
        assign arvalid[p]=shared ? match_both : av[read_b][p];
        assign araddr[32*p+:32]=addr[read_b][32*p+:32];
        assign arlen[8*p+:8]=len[read_b][8*p+:8];
        assign ar_hand[0][p]=arready[p] && (shared ? match_both : !read_b);
        assign ar_hand[1][p]=arready[p] && (shared ? match_both : read_b);
        assign rready[p]=shared ? (rr[0][p] && rr[1][p]) : rr[read_b][p];
        assign r_hand[0][p]=rvalid[p] && (shared ? rr[1][p] : !read_b);
        assign r_hand[1][p]=rvalid[p] && (shared ? rr[0][p] : read_b);
    end
    assign agreement_error=|mismatch;
    assign awaddr=wa[write_b];assign awlen=wlen[write_b];assign awvalid=avw[write_b];
    assign wdata=wd[write_b];assign wvalid=wv[write_b];assign wstrb=strobe[write_b];assign wlast=wl[write_b];assign bready=br[write_b];
    for(genvar h=0;h<2;h=h+1)begin: heads
        gemma_resident_head head(.clk,.resetn,.cmd_valid(fired_cmd && (h==0 || pair_mode)),.cmd_ready(busy_ready[h]),
            .cmd_op(8'd16),.cmd_index(10'd16),.cmd_epoch(16'd1),.cmd_position(position+16'(h)),
            .cmd_width(32'd640),.cmd_rows(32'd2048),.cmd_src0(h==0?act0:act1),.cmd_src1(weight),.cmd_src2(32'd0),.cmd_dst(h==0?dst0:dst1),
            .retire_valid(retired[h]),.retire_ready(retire_valid && retire_ready),.retire_fault(fault[h]),
            .retire_read_bytes(logical_read[h*32+:32]),.retire_write_bytes(logical_write[h*32+:32]),
            .araddr(addr[h]),.arlen(len[h]),.arvalid(av[h]),.arready(ar_hand[h]),.rdata,.rresp(8'd0),.rlast,.rvalid(r_hand[h]),.rready(rr[h]),
            .awaddr(wa[h]),.awlen(wlen[h]),.awvalid(avw[h]),.awready(awready && write_b==h),
            .wdata(wd[h]),.wstrb(strobe[h]),.wlast(wl[h]),.wvalid(wv[h]),.wready(wready && write_b==h),
            .bvalid(bvalid && write_b==h),.bready(br[h]),.bresp(2'd0));
    end
endmodule
