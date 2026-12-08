`timescale 1ps/1ps
// Reduced four-command ROM, real production scheduler, move endpoint, local
// transport, resident arithmetic, bridge and actual four-port arbitration cut.
module scheduled_tb;
    bit clk,head_clk,resetn,head_resetn,begin_valid,token_valid,result_ready;
    int half,phase;
    always #4000 clk=!clk;
    initial begin
        if (!$value$plusargs("half=%d",half) || !$value$plusargs("phase=%d",phase)) $fatal;
        if (phase>0) #(phase);
        forever #(half) head_clk=!head_clk;
    end
    reg [15:0] job_epoch=7;
`ifdef GEMMA_DUAL_HEAD
    wire sys_run,head_run;
    gemma_dual_reset model_reset_fence(.*);
`else
    wire sys_run=resetn;
`endif
    wire begin_ready,token_ready,result_valid,result_is_begin,result_has_token;
    wire [1:0] result_status;wire [31:0] result_token_id,issued_commands,retired_commands,stale_completions;
    wire cmd_valid,cmd_ready,retire_valid,retire_ready,retire_fault,line_contained;
    wire [7:0] cmd_op,cmd_layer;wire [9:0] cmd_index,retire_index;
    wire [15:0] cmd_epoch,cmd_position,retire_epoch,retire_position;
    wire [17:0] cmd_token_id;wire [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_src2,cmd_dst;
    wire [31:0] retire_read_bytes,retire_write_bytes,retire_token_id,mem_addr;
    wire selected=cmd_op==14;
    gemma_decoder scheduler(.resetn(sys_run),.begin_epoch(job_epoch),.begin_bases({32'h70000000,32'h60000000,32'h50000000,32'h40000000,
        32'h30000000,32'h20000000,32'h10000000}),.token_epoch(job_epoch),.token_position(16'd0),.token_id(32'd0),
        .token_gather(1'b1),.line_probe_addr(mem_addr),.retire_quiescent(1'b1),.cmd_head(),.cmd_read_bytes(),.cmd_write_bytes(),
        .cmd_first_key(),.cmd_visible_keys(),.*);
    wire hr,hv,hf,mr,mv,mf;
    wire [9:0] hi,mi;wire [15:0] he,me,hp,mp;wire [31:0] hrd,mrd,hwr,mwr;wire [17:0] ht;
    assign cmd_ready=selected?hr:mr;
    assign {retire_valid,retire_fault,retire_index,retire_epoch,retire_position,retire_read_bytes,retire_write_bytes}=
           selected?{hv,hf,hi,he,hp,hrd,hwr}:{mv,mf,mi,me,mp,mrd,mwr};
    assign retire_token_id=selected?{14'd0,ht}:0;
    wire mem_valid,mem_ready,mem_write,rsp_valid,rsp_ready,rsp_error;wire [127:0] mem_wdata,rsp_data;
    gemma_move_endpoint move(.resetn(sys_run),.cmd_valid(cmd_valid && !selected),.cmd_ready(mr),.retire_valid(mv),
        .retire_ready(retire_ready && !selected),.retire_fault(mf),.retire_index(mi),.retire_epoch(me),.retire_position(mp),
        .retire_read_bytes(mrd),.retire_write_bytes(mwr),.*);
    wire ss_arv,ss_awv,ss_wv,ss_rr,ss_br,ss_wlast,ss_arr,ss_awr,ss_wr,ss_rv,ss_bv,ss_rlast;
    wire [31:0] ss_araddr,ss_awaddr;wire [7:0] ss_arlen,ss_awlen;wire [127:0] ss_wdata,ss_rdata;
    wire [15:0] ss_wstrb;wire [1:0] ss_rresp,ss_bresp;
    gemma_tensor_axi #(.READ_LINES(1)) local_axi(.reset(!sys_run),.line_allowed(line_contained),
        .line_flush(!retire_ready || selected || mv),.m_axi_arvalid(ss_arv),.m_axi_araddr(ss_araddr),.m_axi_arlen(ss_arlen),
        .m_axi_arready(ss_arr),.m_axi_rvalid(ss_rv),.m_axi_rready(ss_rr),.m_axi_rdata(ss_rdata),.m_axi_rresp(ss_rresp),
        .m_axi_rlast(ss_rlast),.m_axi_awvalid(ss_awv),.m_axi_awaddr(ss_awaddr),.m_axi_awlen(ss_awlen),
        .m_axi_awready(ss_awr),.m_axi_wdata(ss_wdata),.m_axi_wstrb(ss_wstrb),.m_axi_wlast(ss_wlast),
        .m_axi_wvalid(ss_wv),.m_axi_wready(ss_wr),.m_axi_bvalid(ss_bv),.m_axi_bready(ss_br),.m_axi_bresp(ss_bresp),
        .m_axi_arsize(),.m_axi_arburst(),.m_axi_awsize(),.m_axi_awburst(),.*);
    wire [127:0] m_axi_araddr,m_axi_awaddr;wire [31:0] m_axi_arlen,m_axi_awlen;
    wire [11:0] m_axi_arsize,m_axi_awsize;wire [7:0] m_axi_arburst,m_axi_awburst,m_axi_rresp,m_axi_bresp;
    wire [3:0] m_axi_arvalid,m_axi_rready,m_axi_arready,m_axi_rvalid,m_axi_rlast,m_axi_awvalid,m_axi_wvalid,
        m_axi_bready,m_axi_awready,m_axi_wready,m_axi_bvalid,m_axi_wlast;
    wire [511:0] m_axi_rdata,m_axi_wdata;wire [63:0] m_axi_wstrb;
    head_cut_test fabric(.cmd_valid(cmd_valid && selected),.cmd_ready(hr),.retire_valid(hv),.retire_ready(retire_ready && selected),
        .retire_index(hi),.retire_fault(hf),.retire_epoch(he),.retire_position(hp),.retire_token(ht),.retire_reads(hrd),
        .retire_writes(hwr),.use_legacy(1'b0),.*);
    localparam ACT=32'h20001000,WGT=32'h30000000,EMB=32'h60001000,TOKEN=32'h60003000;
    function automatic [127:0] read_value(input [31:0] a);
        int offset,k;bit weight_row;reg [7:0] code;
        weight_row=a>=WGT && a<WGT+5440;

        for(int b=0;b<16;b++) begin
            offset=a-(weight_row?WGT:ACT)+b;k=offset%34;
            code=k==0?0:k==1?8'h3c:weight_row?1+offset/680:1;
            read_value[b*8+:8]=code;
        end
    endfunction
    reg [31:0] local_writes=0,token_writes=0;
    for(genvar p=0;p<4;p++) begin
        reg [31:0] addr;reg [8:0] rbeats;
        reg awhave,whave,bvalid;reg [31:0] awaddr;reg [127:0] data;reg [15:0] strb;
        assign m_axi_arready[p]=head_resetn && rbeats==0;
        assign m_axi_rvalid[p]=head_resetn && rbeats!=0;
        assign m_axi_rlast[p]=rbeats==1;
        assign m_axi_rdata[p*128+:128]=rbeats!=0?read_value(addr):0;
        assign m_axi_rresp[p*2+:2]=0;
        assign m_axi_awready[p]=head_resetn && !awhave && !bvalid;
        assign m_axi_wready[p]=head_resetn && !whave && !bvalid;
        assign m_axi_bvalid[p]=bvalid;
        assign m_axi_bresp[p*2+:2]=0;
        always @(posedge head_clk) begin
            if (!head_resetn || !resetn) begin
                rbeats<=0;awhave<=0;whave<=0;bvalid<=0;
                if (p==0) begin local_writes<=0;token_writes<=0;end
            end
            else begin
                if (m_axi_arvalid[p] && m_axi_arready[p]) begin
                    if (!((m_axi_araddr[32*p+:32]>=ACT && m_axi_araddr[32*p+:32]+16*(1+m_axi_arlen[p*8+:8])<=ACT+768) ||
                          (m_axi_araddr[32*p+:32]>=WGT && m_axi_araddr[32*p+:32]+16*(1+m_axi_arlen[p*8+:8])<=WGT+5440))) $fatal(1,"AR outside test arenas");
                    addr<=m_axi_araddr[32*p+:32];rbeats<={1'b0,m_axi_arlen[p*8+:8]}+1'b1;
                end
                if (m_axi_rvalid[p] && m_axi_rready[p]) begin addr<=addr+16;rbeats<=rbeats-1'b1;end
                if (m_axi_awvalid[p] && m_axi_awready[p]) begin
                    if (p!=0 || m_axi_awlen[8*p+:8]!=0) $fatal;
                    awhave<=1;awaddr<=m_axi_awaddr[32*p+:32];
                end
                if (m_axi_wvalid[p] && m_axi_wready[p]) begin
                    if (p!=0 || !m_axi_wlast[p]) $fatal;
                    whave<=1;data<=m_axi_wdata[128*p+:128];strb<=m_axi_wstrb[16*p+:16];
                end
                if (awhave && whave) begin
                    awhave<=0;whave<=0;bvalid<=1;
                    if (awaddr==TOKEN) begin
                        if (strb!=15 || data[31:0]!=7 || local_writes!=160*(token_writes+1)) $fatal(1,"token or ownership");
                        token_writes<=token_writes+1;
                    end else begin
                        if (awaddr!=EMB+16*(local_writes%160) || strb!=16'hffff || data!={4{32'h3f800000}})
                            $fatal(1,"embedding address, enables or FP32 %h %h",awaddr,data);
                        local_writes<=local_writes+1;
                    end
                end
                if (bvalid && m_axi_bready[p]) bvalid<=0;
            end
        end
    end
    task automatic start_job;
        repeat(6) @(negedge clk);
        begin_valid=1;@(negedge clk);begin_valid=0;
        wait(result_valid);if (!result_is_begin || result_status!=0 || retired_commands!=1) $fatal(1,"begin");
        @(negedge clk);result_ready=1;@(negedge clk);result_ready=0;
        token_valid=1;@(negedge clk);token_valid=0;
    endtask
    initial begin
        repeat(8) @(negedge clk);resetn=1;
        repeat(3) @(negedge head_clk);head_resetn=1;
`ifdef GEMMA_DUAL_HEAD
        start_job();
        wait(local_writes==1);@(negedge head_clk);head_resetn=0;
        repeat(7) @(negedge clk);
        if (result_valid || issued_commands || retired_commands || local_writes) $fatal(1,"head-only abort of local");
        head_resetn=1;job_epoch=8;start_job();
        wait(cmd_index==2 && m_axi_arvalid[0] && m_axi_arready[0]);@(negedge clk);resetn=0;
        repeat(7) @(negedge clk);
        if (result_valid || issued_commands || retired_commands || local_writes) $fatal(1,"system-only abort of head");
        resetn=1;
`endif
        job_epoch=9;start_job();
        wait(result_valid);
        repeat(7) begin
            @(negedge clk);
            if (!result_valid || result_is_begin || !result_has_token || result_status!=0 || result_token_id!=7 ||
                issued_commands!=5 || retired_commands!=5 || stale_completions!=0 || local_writes!=320 || token_writes!=2)
                $fatal(1,"scheduled result %0d %0d %0d %0d %0d",result_status,issued_commands,retired_commands,local_writes,token_writes);
        end
        $display("PASS scheduler epoch=9 pos=0 ops=1,2,14,2,14 token=7 local_f32=1280 head_writes=2 stale=0");
        $finish;
    end
    initial begin #200000000; $fatal(1,"scheduler timeout");end
endmodule
