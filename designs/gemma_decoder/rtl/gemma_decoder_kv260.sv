`timescale 1ns/1ps
`default_nettype none
// The four HP ports share a clock. The optional head has its own clock and reset.
module gemma_decoder_kv260 #(parameter DECK_FILE = "deck.hex", parameter READ_LINES=1) (
    input wire clk, resetn,
`ifdef GEMMA_DUAL_HEAD
    input wire head_clk, head_resetn,
`endif
    input wire [15:0] s_axi_awaddr, input wire [2:0] s_axi_awprot,
    input wire s_axi_awvalid, output wire s_axi_awready,
    input wire [31:0] s_axi_wdata, input wire [3:0] s_axi_wstrb,
    input wire s_axi_wvalid, output wire s_axi_wready,
    output wire [1:0] s_axi_bresp, output wire s_axi_bvalid, input wire s_axi_bready,
    input wire [15:0] s_axi_araddr, input wire [2:0] s_axi_arprot,
    input wire s_axi_arvalid, output wire s_axi_arready,
    output wire [31:0] s_axi_rdata, output wire [1:0] s_axi_rresp,
    output wire s_axi_rvalid, input wire s_axi_rready,
    output wire [127:0] m_axi_araddr,
    output wire [31:0] m_axi_arlen,
    output wire [11:0] m_axi_arsize,
    output wire [7:0] m_axi_arburst,
    output wire [3:0] m_axi_arvalid,
    output wire [3:0] m_axi_rready,
    input wire [3:0] m_axi_arready,
    input wire [3:0] m_axi_rvalid,
    input wire [511:0] m_axi_rdata,
    input wire [7:0] m_axi_rresp,
    input wire [3:0] m_axi_rlast,
    output wire [127:0] m_axi_awaddr,
    output wire [31:0] m_axi_awlen,
    output wire [11:0] m_axi_awsize,
    output wire [7:0] m_axi_awburst,
    output wire [3:0] m_axi_awvalid,
    output wire [511:0] m_axi_wdata,
    output wire [63:0] m_axi_wstrb,
    output wire [3:0] m_axi_wlast,
    output wire [3:0] m_axi_wvalid,
    output wire [3:0] m_axi_bready,
    input wire [3:0] m_axi_awready,
    input wire [3:0] m_axi_wready,
    input wire [3:0] m_axi_bvalid,
    input wire [7:0] m_axi_bresp
);
`ifdef GEMMA_DUAL_HEAD
    wire sys_run,head_run;
    (* KEEP_HIERARCHY="YES" *) gemma_dual_reset reset_fence(.*);
    `define GEMMA_DECODER_RUN sys_run
`else
    `define GEMMA_DECODER_RUN resetn
`endif
    localparam [31:0] BUILT_OPS = 32'h00035ffe;
    wire local_memory_idle, projection_ready, head_ready;
    wire all_endpoints_idle=local_memory_idle && projection_ready && head_ready;
    wire begin_valid,begin_ready,token_valid,token_ready,token_gather;
    wire [15:0] begin_epoch,token_epoch,token_position;
    wire [223:0] begin_bases;
    wire [31:0] token_id;
    wire result_valid,result_ready,result_is_begin,result_has_token;
    wire [1:0] result_status;
    wire [31:0] result_token_id,issued_commands,retired_commands,stale_completions;

    wire cmd_valid,cmd_ready;
    wire [7:0] cmd_op,cmd_layer,cmd_head;
    wire [9:0] cmd_index;
    wire [15:0] cmd_epoch,cmd_position,cmd_first_key,cmd_visible_keys;
    wire [17:0] cmd_token_id;
    wire [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_src2,cmd_dst,cmd_read_bytes,cmd_write_bytes;
    // Head, native projection and native FFN time-share the four resident lanes.
    wire selected_head=cmd_op==14 || cmd_op==16 || cmd_op==17;
    wire selected_projection=cmd_op==6;
    wire external_retire_ready,projection_retire,head_retire,projection_fault,head_fault;
    wire [9:0] projection_index,head_index;
    wire [15:0] projection_epoch,head_epoch,projection_position,head_position;
    wire [31:0] projection_read_bytes,projection_write_bytes,head_read_bytes,head_write_bytes;
    wire [17:0] head_token;
    reg unsupported;
    wire unsupported_op=!selected_head && !selected_projection;
    wire external_retire_valid=selected_head ? head_retire : selected_projection ? projection_retire : unsupported;
    wire external_retire_quiescent=1'b1;
    wire external_retire_fault=selected_head ? head_fault : selected_projection ? projection_fault : 1'b1;
    wire [9:0] external_retire_index=selected_head ? head_index : selected_projection ? projection_index : cmd_index;
    wire [15:0] external_retire_epoch=selected_head ? head_epoch : selected_projection ? projection_epoch : cmd_epoch;
    wire [15:0] external_retire_position=selected_head ? head_position : selected_projection ? projection_position : cmd_position;
    wire [31:0] external_retire_read_bytes=selected_head ? head_read_bytes :
                                         selected_projection ? projection_read_bytes : 32'd0;
    wire [31:0] external_retire_write_bytes=selected_head ? head_write_bytes :
                                          selected_projection ? projection_write_bytes : 32'd0;
    wire [31:0] external_retire_token_id={14'd0,head_token};
    assign cmd_ready=selected_head ? head_ready : selected_projection ? projection_ready : !unsupported;

    always @(posedge clk) begin
        if (!`GEMMA_DECODER_RUN || (unsupported && external_retire_ready)) unsupported<=0;
        else if (unsupported_op && cmd_valid && cmd_ready) unsupported<=1;
    end

    gemma_decoder_control #(.OP_MASK(BUILT_OPS), .FALLBACK_MASK(0)) host_control(.resetn(`GEMMA_DECODER_RUN),.*);

    wire [31:0] local_araddr;
    wire [7:0] local_arlen;
    wire [2:0] local_arsize;
    wire [1:0] local_arburst;
    wire local_arvalid;
    wire local_rready;
    wire local_arready;
    wire local_rvalid;
    wire [127:0] local_rdata;
    wire [1:0] local_rresp;
    wire local_rlast;
    wire [31:0] local_awaddr;
    wire [7:0] local_awlen;
    wire [2:0] local_awsize;
    wire [1:0] local_awburst;
    wire local_awvalid;
    wire [127:0] local_wdata;
    wire [15:0] local_wstrb;
    wire local_wlast;
    wire local_wvalid;
    wire local_bready;
    wire local_awready;
    wire local_wready;
    wire local_bvalid;
    wire [1:0] local_bresp;
    wire [31:0] projection_araddr;
    wire [7:0] projection_arlen;
    wire [2:0] projection_arsize;
    wire [1:0] projection_arburst;
    wire projection_arvalid;
    wire projection_rready;
    wire projection_arready;
    wire projection_rvalid;
    wire [127:0] projection_rdata;
    wire [1:0] projection_rresp;
    wire projection_rlast;
    wire [31:0] projection_awaddr;
    wire [7:0] projection_awlen;
    wire [2:0] projection_awsize;
    wire [1:0] projection_awburst;
    wire projection_awvalid;
    wire [127:0] projection_wdata;
    wire [15:0] projection_wstrb;
    wire projection_wlast;
    wire projection_wvalid;
    wire projection_bready;
    wire projection_awready;
    wire projection_wready;
    wire projection_bvalid;
    wire [1:0] projection_bresp;
    wire [127:0] head_araddr;
    wire [31:0] head_arlen;
    wire [11:0] head_arsize;
    wire [7:0] head_arburst;
    wire [3:0] head_arvalid;
    wire [3:0] head_rready;
    wire [3:0] head_arready;
    wire [3:0] head_rvalid;
    wire [511:0] head_rdata;
    wire [7:0] head_rresp;
    wire [3:0] head_rlast;
    wire [31:0] head_awaddr;
    wire [7:0] head_awlen;
    wire [2:0] head_awsize;
    wire [1:0] head_awburst;
    wire head_awvalid;
    wire [127:0] head_wdata;
    wire [15:0] head_wstrb;
    wire head_wlast;
    wire head_wvalid;
    wire head_bready;
    wire head_awready;
    wire head_wready;
    wire head_bvalid;
    wire [1:0] head_bresp;

    gemma_decoder_system #(.DECK_FILE(DECK_FILE),.READ_LINES(READ_LINES)) system(
        .m_axi_araddr(local_araddr),
        .m_axi_arlen(local_arlen),
        .m_axi_arsize(local_arsize),
        .m_axi_arburst(local_arburst),
        .m_axi_arvalid(local_arvalid),
        .m_axi_rready(local_rready),
        .m_axi_arready(local_arready),
        .m_axi_rvalid(local_rvalid),
        .m_axi_rdata(local_rdata),
        .m_axi_rresp(local_rresp),
        .m_axi_rlast(local_rlast),
        .m_axi_awaddr(local_awaddr),
        .m_axi_awlen(local_awlen),
        .m_axi_awsize(local_awsize),
        .m_axi_awburst(local_awburst),
        .m_axi_awvalid(local_awvalid),
        .m_axi_wdata(local_wdata),
        .m_axi_wstrb(local_wstrb),
        .m_axi_wlast(local_wlast),
        .m_axi_wvalid(local_wvalid),
        .m_axi_bready(local_bready),
        .m_axi_awready(local_awready),
        .m_axi_wready(local_wready),
        .m_axi_bvalid(local_bvalid),
        .m_axi_bresp(local_bresp),
        .resetn(`GEMMA_DECODER_RUN),.*
    );

    wire [18:0] cfg_awaddr;
    wire cfg_awvalid;
    wire cfg_awready;
    wire [31:0] cfg_wdata;
    wire [3:0] cfg_wstrb;
    wire cfg_wvalid;
    wire cfg_wready;
    wire [1:0] cfg_bresp;
    wire cfg_bvalid;
    wire cfg_bready;
    wire [18:0] cfg_araddr;
    wire cfg_arvalid;
    wire cfg_arready;
    wire [31:0] cfg_rdata;
    wire [1:0] cfg_rresp;
    wire cfg_rvalid;
    wire cfg_rready;
    gemma_pfl_endpoint projection_dispatch(
        .resetn(`GEMMA_DECODER_RUN),
        .cmd_valid(cmd_valid && selected_projection), .cmd_ready(projection_ready),
        .retire_valid(projection_retire), .retire_ready(external_retire_ready && selected_projection),
        .retire_fault(projection_fault), .retire_index(projection_index),
        .retire_epoch(projection_epoch), .retire_position(projection_position),
        .retire_read_bytes(projection_read_bytes), .retire_write_bytes(projection_write_bytes), .*
    );
    kv260_live_prefill #(.DECODE_ONLY(1),.ENABLE_EXACT_Q8(0),.ENABLE_EXACT_FFN(0)) projection(
        .clk(clk), .resetn(`GEMMA_DECODER_RUN), .s_axi_awprot(0), .s_axi_arprot(0),
        .s_axi_awaddr(cfg_awaddr),
        .s_axi_awvalid(cfg_awvalid),
        .s_axi_awready(cfg_awready),
        .s_axi_wdata(cfg_wdata),
        .s_axi_wstrb(cfg_wstrb),
        .s_axi_wvalid(cfg_wvalid),
        .s_axi_wready(cfg_wready),
        .s_axi_bresp(cfg_bresp),
        .s_axi_bvalid(cfg_bvalid),
        .s_axi_bready(cfg_bready),
        .s_axi_araddr(cfg_araddr),
        .s_axi_arvalid(cfg_arvalid),
        .s_axi_arready(cfg_arready),
        .s_axi_rdata(cfg_rdata),
        .s_axi_rresp(cfg_rresp),
        .s_axi_rvalid(cfg_rvalid),
        .s_axi_rready(cfg_rready),
        .m_axi_araddr(projection_araddr),
        .m_axi_arlen(projection_arlen),
        .m_axi_arsize(projection_arsize),
        .m_axi_arburst(projection_arburst),
        .m_axi_arvalid(projection_arvalid),
        .m_axi_rready(projection_rready),
        .m_axi_arready(projection_arready),
        .m_axi_rvalid(projection_rvalid),
        .m_axi_rdata(projection_rdata),
        .m_axi_rresp(projection_rresp),
        .m_axi_rlast(projection_rlast),
        .m_axi_awaddr(projection_awaddr),
        .m_axi_awlen(projection_awlen),
        .m_axi_awsize(projection_awsize),
        .m_axi_awburst(projection_awburst),
        .m_axi_awvalid(projection_awvalid),
        .m_axi_wdata(projection_wdata),
        .m_axi_wstrb(projection_wstrb),
        .m_axi_wlast(projection_wlast),
        .m_axi_wvalid(projection_wvalid),
        .m_axi_bready(projection_bready),
        .m_axi_awready(projection_awready),
        .m_axi_wready(projection_wready),
        .m_axi_bvalid(projection_bvalid),
        .m_axi_bresp(projection_bresp)
    );
 `ifdef GEMMA_DUAL_HEAD
    wire head_owner;
    (* KEEP_HIERARCHY="yes" *) gemma_clocked_resident_head head(.head_clk(head_clk),.head_resetn(head_run),.resetn(sys_run),.head_owner(head_owner),
`else
    gemma_resident_head head(
`endif
        .cmd_valid(cmd_valid && selected_head), .cmd_ready(head_ready),
        .retire_valid(head_retire), .retire_ready(external_retire_ready && selected_head),
        .retire_fault(head_fault), .retire_index(head_index), .retire_epoch(head_epoch),
        .retire_position(head_position), .retire_read_bytes(head_read_bytes),
        .retire_write_bytes(head_write_bytes), .retire_token_id(head_token),
        .trace_valid(), .trace_id(), .trace_score(), .capability(), .body_capability(),
        .ffn_phase(), .ffn_hidden_valid(), .ffn_hidden_index(), .ffn_hidden_block(),
        .araddr(head_araddr),
        .arlen(head_arlen),
        .arsize(head_arsize),
        .arburst(head_arburst),
        .arvalid(head_arvalid),
        .rready(head_rready),
        .arready(head_arready),
        .rvalid(head_rvalid),
        .rdata(head_rdata),
        .rresp(head_rresp),
        .rlast(head_rlast),
        .awaddr(head_awaddr),
        .awlen(head_awlen),
        .awsize(head_awsize),
        .awburst(head_awburst),
        .awvalid(head_awvalid),
        .wdata(head_wdata),
        .wstrb(head_wstrb),
        .wlast(head_wlast),
        .wvalid(head_wvalid),
        .bready(head_bready),
        .awready(head_awready),
        .wready(head_wready),
        .bvalid(head_bvalid),
        .bresp(head_bresp),
        .*
    );

    // The ROM opcode stays stable until the only active endpoint has
    // retired. Every endpoint retires after draining both read and write work.
    // Native projection and native FFN share the head's four readers and
    // FP32 lanes. Legacy Q40 projection uses HP2. Local DDR and head
    // return traffic share HP0 at different points in the token sequence.
    genvar port;
`ifdef GEMMA_DUAL_HEAD
    generate
`include "dual_head_hp.svh"
    endgenerate
`else
    generate for (port=0; port<4; port=port+1) begin : hp
        assign m_axi_araddr[port*32 +: 32] = selected_head ? head_araddr[port*32 +: 32] :
                 (port==2 && selected_projection) ? projection_araddr :
                 (port==0 && !selected_projection) ? local_araddr : 32'd0;
        assign m_axi_arlen[port*8 +: 8] = selected_head ? head_arlen[port*8 +: 8] :
                 (port==2 && selected_projection) ? projection_arlen :
                 (port==0 && !selected_projection) ? local_arlen : 8'd0;
        assign m_axi_arsize[port*3 +: 3] = selected_head ? head_arsize[port*3 +: 3] :
                 (port==2 && selected_projection) ? projection_arsize :
                 (port==0 && !selected_projection) ? local_arsize : 3'd0;
        assign m_axi_arburst[port*2 +: 2] = selected_head ? head_arburst[port*2 +: 2] :
                 (port==2 && selected_projection) ? projection_arburst :
                 (port==0 && !selected_projection) ? local_arburst : 2'd0;
        assign m_axi_arvalid[port*1 +: 1] = selected_head ? head_arvalid[port*1 +: 1] :
                 (port==2 && selected_projection) ? projection_arvalid :
                 (port==0 && !selected_projection) ? local_arvalid : 1'd0;
        assign m_axi_rready[port*1 +: 1] = selected_head ? head_rready[port*1 +: 1] :
                 (port==2 && selected_projection) ? projection_rready :
                 (port==0 && !selected_projection) ? local_rready : 1'd0;
        assign m_axi_awaddr[port*32 +: 32] = (port==0 && selected_head) ? head_awaddr :
                 (port==2 && selected_projection) ? projection_awaddr :
                 (port==0 && !selected_head && !selected_projection) ? local_awaddr : 32'd0;
        assign m_axi_awlen[port*8 +: 8] = (port==0 && selected_head) ? head_awlen :
                 (port==2 && selected_projection) ? projection_awlen :
                 (port==0 && !selected_head && !selected_projection) ? local_awlen : 8'd0;
        assign m_axi_awsize[port*3 +: 3] = (port==0 && selected_head) ? head_awsize :
                 (port==2 && selected_projection) ? projection_awsize :
                 (port==0 && !selected_head && !selected_projection) ? local_awsize : 3'd0;
        assign m_axi_awburst[port*2 +: 2] = (port==0 && selected_head) ? head_awburst :
                 (port==2 && selected_projection) ? projection_awburst :
                 (port==0 && !selected_head && !selected_projection) ? local_awburst : 2'd0;
        assign m_axi_awvalid[port*1 +: 1] = (port==0 && selected_head) ? head_awvalid :
                 (port==2 && selected_projection) ? projection_awvalid :
                 (port==0 && !selected_head && !selected_projection) ? local_awvalid : 1'd0;
        assign m_axi_wdata[port*128 +: 128] = (port==0 && selected_head) ? head_wdata :
                 (port==2 && selected_projection) ? projection_wdata :
                 (port==0 && !selected_head && !selected_projection) ? local_wdata : 128'd0;
        assign m_axi_wstrb[port*16 +: 16] = (port==0 && selected_head) ? head_wstrb :
                 (port==2 && selected_projection) ? projection_wstrb :
                 (port==0 && !selected_head && !selected_projection) ? local_wstrb : 16'd0;
        assign m_axi_wlast[port*1 +: 1] = (port==0 && selected_head) ? head_wlast :
                 (port==2 && selected_projection) ? projection_wlast :
                 (port==0 && !selected_head && !selected_projection) ? local_wlast : 1'd0;
        assign m_axi_wvalid[port*1 +: 1] = (port==0 && selected_head) ? head_wvalid :
                 (port==2 && selected_projection) ? projection_wvalid :
                 (port==0 && !selected_head && !selected_projection) ? local_wvalid : 1'd0;
        assign m_axi_bready[port*1 +: 1] = (port==0 && selected_head) ? head_bready :
                 (port==2 && selected_projection) ? projection_bready :
                 (port==0 && !selected_head && !selected_projection) ? local_bready : 1'd0;
    end endgenerate
    assign head_arready=selected_head ? m_axi_arready : 4'd0;
    assign projection_arready=selected_projection ? m_axi_arready[2 +: 1] : 1'd0;
    assign local_arready=!selected_head && !selected_projection ? m_axi_arready[0 +: 1] : 1'd0;
    assign head_rvalid=selected_head ? m_axi_rvalid : 4'd0;
    assign projection_rvalid=selected_projection ? m_axi_rvalid[2 +: 1] : 1'd0;
    assign local_rvalid=!selected_head && !selected_projection ? m_axi_rvalid[0 +: 1] : 1'd0;
    assign head_rdata=selected_head ? m_axi_rdata : 512'd0;
    assign projection_rdata=selected_projection ? m_axi_rdata[256 +: 128] : 128'd0;
    assign local_rdata=!selected_head && !selected_projection ? m_axi_rdata[0 +: 128] : 128'd0;
    assign head_rresp=selected_head ? m_axi_rresp : 8'd0;
    assign projection_rresp=selected_projection ? m_axi_rresp[4 +: 2] : 2'd0;
    assign local_rresp=!selected_head && !selected_projection ? m_axi_rresp[0 +: 2] : 2'd0;
    assign head_rlast=selected_head ? m_axi_rlast : 4'd0;
    assign projection_rlast=selected_projection ? m_axi_rlast[2 +: 1] : 1'd0;
    assign local_rlast=!selected_head && !selected_projection ? m_axi_rlast[0 +: 1] : 1'd0;
    assign head_awready=selected_head ? m_axi_awready[0 +: 1] : 1'd0;
    assign projection_awready=selected_projection ? m_axi_awready[2 +: 1] : 1'd0;
    assign local_awready=!selected_head && !selected_projection ? m_axi_awready[0 +: 1] : 1'd0;
    assign head_wready=selected_head ? m_axi_wready[0 +: 1] : 1'd0;
    assign projection_wready=selected_projection ? m_axi_wready[2 +: 1] : 1'd0;
    assign local_wready=!selected_head && !selected_projection ? m_axi_wready[0 +: 1] : 1'd0;
    assign head_bvalid=selected_head ? m_axi_bvalid[0 +: 1] : 1'd0;
    assign projection_bvalid=selected_projection ? m_axi_bvalid[2 +: 1] : 1'd0;
    assign local_bvalid=!selected_head && !selected_projection ? m_axi_bvalid[0 +: 1] : 1'd0;
    assign head_bresp=selected_head ? m_axi_bresp[0 +: 2] : 2'd0;
    assign projection_bresp=selected_projection ? m_axi_bresp[4 +: 2] : 2'd0;
    assign local_bresp=!selected_head && !selected_projection ? m_axi_bresp[0 +: 2] : 2'd0;
`endif
`undef GEMMA_DECODER_RUN
endmodule
`default_nettype wire
