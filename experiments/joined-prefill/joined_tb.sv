// Bounded numerical cut. The ROM, scheduler and routed head are the candidate design.
// Each non-selected command is acknowledged by the external fixture; its arithmetic is outside this cut.
module joined_tb(input wire clk,resetn,begin_valid,token_valid,token_pair,token_gather,result_ready,
    input wire [15:0] begin_epoch,token_epoch,token_position,input wire [223:0] begin_bases,
    input wire [31:0] token_id,token_second_id,pair_scratch,
    output wire begin_ready,token_ready,result_valid,result_has_token,result_is_begin,
    output wire [1:0] result_status,output wire [31:0] result_token_id,issued_commands,retired_commands,stale_completions,
    output wire cmd_valid,cmd_ready,cmd_shared,kv_commit,kv_commit_one,first_published,
    output wire [7:0] cmd_op,cmd_layer,output wire [15:0] cmd_epoch,cmd_position,
    output wire [9:0] cmd_index,output wire [31:0] cmd_src0,cmd_src1,cmd_src2,cmd_dst,cmd_second_src0,cmd_second_dst,
    output wire [31:0] cmd_width,cmd_rows,cmd_read_bytes,cmd_write_bytes,output wire [15:0] cmd_visible_keys,
    output wire [17:0] cmd_token_id,input wire commit_done,commit_fault,
    input wire mock_fault,input wire mock_stale,input wire [31:0] mock_token,
    output wire real_cut,retire_valid,retire_ready,retire_fault,output wire [127:0] araddr,output wire [31:0] arlen,
    output wire [3:0] arvalid,input wire [3:0] arready,input wire [511:0] rdata,input wire [7:0] rresp,
    input wire [3:0] rlast,rvalid,output wire [3:0] rready,output wire [31:0] awaddr,output wire [7:0] awlen,
    output wire awvalid,input wire awready,output wire [127:0] wdata,output wire [15:0] wstrb,output wire wlast,wvalid,
    input wire wready,bvalid,input wire [1:0] bresp,output wire bready
);
    wire context_one,pair_active,pair_clear,pair_rewind;
    wire [15:0] pair_first_position,cmd_first_key;
    wire [31:0] kv_base;
    wire [7:0] cmd_head;
    reg mock_pending;
    always @(posedge clk)
        if(!resetn) mock_pending<=0;
        else if(!real_cut && cmd_valid && cmd_ready) mock_pending<=1;
        else if(!real_cut && retire_valid && retire_ready && !mock_stale) mock_pending<=0;
    assign real_cut=pair_active && cmd_shared && cmd_layer==0;
    wire hready,hret,hfault,ok2,fail2;
    wire [15:0] hepoch,hposition;wire [9:0] hindex;
    wire [31:0] hread,hwrite;wire [17:0] htoken;
    assign cmd_ready=real_cut ? hready : !mock_pending;
    assign retire_valid=real_cut ? hret : mock_pending;
    assign retire_fault=real_cut ? hfault : mock_fault;
    gemma_decoder scheduler(.line_probe_addr(32'b0),.line_contained(),
        .second_retire_ok(!real_cut || ok2),.second_only_failed(real_cut && fail2),
        .retire_quiescent(1'b1),.retire_epoch(real_cut ? hepoch : cmd_epoch+mock_stale),
        .retire_position(real_cut ? hposition : cmd_position),.retire_index(real_cut ? hindex : cmd_index),
        .retire_read_bytes(real_cut ? hread : cmd_read_bytes),.retire_write_bytes(real_cut ? hwrite : cmd_write_bytes),
        .retire_token_id(real_cut ? {14'd0,htoken} : mock_token),.*);
    gemma_pair_head_route head(.cmd_valid(real_cut && cmd_valid),.cmd_ready(hready),.retire_valid(hret),
        .retire_ready(real_cut && retire_ready),.retire_fault(hfault),.retire_index(hindex),.retire_epoch(hepoch),
        .retire_position(hposition),.retire_token_id(htoken),.retire_read_bytes(hread),.retire_write_bytes(hwrite),
        .second_retire_ok(ok2),.second_only_failed(fail2),.capability(),.body_capability(),.arsize(),.arburst(),.awsize(),.awburst(),
        .trace_valid(),.trace_id(),.trace_score(),.ffn_phase(),.ffn_hidden_valid(),.ffn_hidden_index(),.ffn_hidden_block(),.*);
endmodule
